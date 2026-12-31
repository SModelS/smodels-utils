#!/usr/bin/env python3

"""
.. module:: plotRatio.py
   :synopsis: plots the ratio between two similar results, typically
              the ration of the upper limit from the UL map, and the
              upper limit computed from combining the efficiency maps.
"""

import glob
import itertools
import logging
import os
import subprocess
import time
import warnings

import matplotlib
import matplotlib.pyplot as plt
import numpy
from scipy.interpolate import griddata
from scipy.spatial import QhullError

from smodels_utils.helper import prettyDescriptions
from smodels_utils.helper.terminalcolors import *
from smodels_utils.helper.various import getValidationDataPathName
from validation.plottingFuncs import convertNewAxes, statModelLabelFromFileName, \
        checkKfactors
from validation.validationHelpers import getValidationFileContent, shortTxName, \
       mergeValidationData, intifyAxesTitle
import validationHelpers
from validationHelpers import getAxisType, axisV2ToV3, evalStr

from typing import Optional, Tuple, Union

warnings.filterwarnings("ignore")

logger = logging.getLogger(__name__)


def printPlotRatio ( msg : str, label : str = "[plotRatio]" ):
    """ print a message with the plotRatio label in pink

    :param msg: the message to print, without the label
    :param label: the label to print in pink
    """
    print ( f"{PINK}{label}{RESET} {msg}" )


def hasDebPkg() -> Optional[bool]:
    """ do we have the package installed """
    import distutils.spawn
    dpkg = distutils.spawn.find_executable("dpkg")
    if dpkg == None:
        print ( "we are not on a debian-based distro, skipping check for cm-super-minimal. could be you have to install texlive-type1cm" )
        return
    a = subprocess.getoutput ( "dpkg -l cm-super-minimal | tail -n 1" )
    if a.startswith("ii"):
        return True
    print ( "error, you need cm-super-minimal installed! (apt install cm-super-minimal)" )
    return
    #sys.exit(-1)

def axisHash ( axes_ : Union[dict,list] ) -> int:
    ret = 0
    axes = convertNewAxes ( axes_ )
    for ctr,a in enumerate(axes):
        ret += 10**(4*ctr)*int(a)
    return ret

def _contourSegments ( cs ) -> list:
    """ extract the contour segments from a matplotlib contour object,
    as a list of segments, where each segment is a list of
    { "x": x, "y": y } points. Handles both old and new matplotlib APIs.
    """
    if hasattr ( cs, "get_paths" ):  # matplotlib >= 3.5
        paths = cs.get_paths()
    elif hasattr ( cs, "collections" ) and len ( cs.collections ) > 0:
        paths = cs.collections[0].get_paths()
    elif hasattr ( cs, "_paths" ):
        paths = cs._paths
    else:
        return []
    segments = []
    for path in paths:
        vertices = path.vertices
        if len ( vertices ) == 0:
            continue
        codes = path.codes
        if codes is None:  # no codes means all points are connected
            codes = [ 1 ] + [ 2 ] * ( len ( vertices ) - 1 )
        segment = []
        for x, y, code in zip ( vertices[:,0], vertices[:,1], codes ):
            if code == 1:  # MOVETO: start of a new segment
                if len ( segment ) >= 2:
                    segments.append ( segment )
                segment = []
            segment.append ( { "x": round ( float ( x ), 5 ),
                               "y": round ( float ( y ), 5 ) } )
        if len ( segment ) >= 2:
            segments.append ( segment )
    return segments

def getSModelSExclusionFromContent ( content : dict ) -> list:
    """ construct the SModelS exclusion contour line(s) from a validation
    dictionary file's content, by interpolating the r = signal/UL values of
    the validation data points and extracting the r = 1 contour.

    :param content: validation file content, as returned by
    getValidationFileContent
    :returns: list of exclusion lines, each a dict of "x" and "y" values.
    An empty list, if no contour can be constructed.
    """
    if not isinstance ( content, dict ):
        return []
    data = content.get ( "data", [] ) or []
    points, values = [], []
    for d in data:
        if not isinstance ( d, dict ):
            continue
        axes = d.get ( "axes" )
        ## the axes are stored either as a dict { "x": x, "y": y },
        ## or as a list [ x, y ]
        if isinstance ( axes, dict ):
            if "x" not in axes or "y" not in axes:
                continue
            x, y = axes["x"], axes["y"]
        elif isinstance ( axes, ( list, tuple ) ) and len ( axes ) >= 2:
            x, y = axes[0], axes[1]
        else:
            continue
        signal, ul = d.get ( "signal" ), d.get ( "UL" )
        if signal is None or ul in [ None, 0 ]:
            continue
        try:
            points.append ( [ float ( x ), float ( y ) ] )
            values.append ( float ( signal ) / float ( ul ) )
        except ( TypeError, ValueError ):
            continue
    if len ( points ) < 3: # too few points to construct a contour
        return []
    xs = sorted ( set ( p[0] for p in points ) )
    ys = sorted ( set ( p[1] for p in points ) )
    if len ( xs ) < 2 or len ( ys ) < 2: # 1d data has no contour
        return []
    grid_x, grid_y = numpy.meshgrid ( xs, ys )
    with warnings.catch_warnings():
        warnings.simplefilter ( "ignore" )
        Z = griddata ( points, values, ( grid_x, grid_y ), method = "linear" )
    if Z is None or not numpy.any ( Z > 1. ) or not numpy.any ( Z < 1. ):
        return []
    ## contour on a scratch figure, so the current plot is not touched
    fig = plt.figure()
    try:
        ax = fig.add_subplot ( 111 )
        cs = ax.contour ( xs, ys, Z, levels = [ 1. ] )
        segments = _contourSegments ( cs )
    finally:
        plt.close ( fig )
    ret = []
    for segment in segments:
        if len ( segment ) < 2:
            continue
        ret.append ( { "x": [ p["x"] for p in segment ],
                       "y": [ p["y"] for p in segment ] } )
    return ret

def addDefaults ( options : dict ) -> dict:
    defaults = { "xmin": None, "xmax": None, "xlabel": None, "ylabel": None,
                 "efficiencies": False, "ymin": None, "ymax": None, "zmin": None,
                 "zmax": None, "title": None, "output": "@eratios_@a_@t@sr.png",
                 "label1": None, "label2": None, "show": False, "meta": False,
                 "copy": False, "SR": None, "comment": None, "zlabel_offset": .9,
                 "expectationType": "aposteriori", "addLogo": False,
                }
    defaults.update(options)
    return defaults

def updateRatiosFile ( figname : str, fbar : float, ferr : float,
        ratiosFile : str = "ratios.txt" ) -> None:
    """ Update ratios.txt with a (figname, fbar, ferr) entry.

    If an entry for figname already exists, it is overwritten.
    Entries are kept sorted lexicographically by figname.
    """
    entries = {}
    if os.path.exists ( ratiosFile ):
        with open ( ratiosFile, "rt" ) as f:
            for line in f:
                line = line.rstrip ( "\n" )
                if not line.strip():
                    continue
                # format: <figname> <fbar> +/- <ferr>
                parts = line.rsplit ( None, 3 )
                name = parts[0] if len ( parts ) == 4 else line.split() [0]
                entries[name] = line
    entries[figname] = f"{figname} {fbar:.2f} +/- {ferr:.2f}"
    with open ( ratiosFile, "wt" ) as f:
        for name in sorted ( entries.keys() ):
            f.write ( entries[name] + "\n" )


def hasAxisInfo ( content : dict ) -> Union[bool,list,dict,None]:
    """ the content of a validation dict file has info about
        the axes? """
    if not "meta" in content:
        return False
    if content["meta"] is None:
        return False
    meta = content["meta"]
    if type(meta) == dict:
        if not "axes" in meta:
            return False
        return meta["axes"]
    if type(meta) == list:
        if meta[0] is None:
            return False
        if not "axes" in meta[0]:
            return False
        return meta[0]["axes"]
    printPlotRatio ( f"when searching for axis info, what case is this: {meta}" )
    return False

def guessLabel ( label : Optional[str], anaId1 : str, anaId2 : str,
        valfile1 : str, content1 : dict ) -> str:
    if label != None:
        return label
    label = "???"
    anaId2l = anaId2.replace("-orig","")
    if anaId2l in anaId1:
        label = anaId1.replace(anaId2,"")
        if "combined" in valfile1:
            label = "combined"
        for c in content1["data"]:
            if "StatModel" in c and c["StatModel"].endswith(".onnx"):
                label = "NN"
                break
    if anaId1 in anaId2:
        ## my id is contained in the other's id, i.e. this is the base
        ## result (e.g. the plain upper limit map) while the other one
        ## is a variant of it, e.g. <anaId1>-ha. label it as UL result
        label = "ul"
    if anaId2 == f"{anaId1}-eff":
        label = "ul"
    if anaId2 == f"{anaId1}-orig":
        label = "ul"
    if "-orig" in anaId1:
        label = "pyhf"
        ## the -orig result is not necessarily pyhf-based; check the
        ## statistical model the validation data was produced with
        for c in content1["data"]:
            if "StatModel" in c:
                label = statModelLabelFromFileName ( c["StatModel"] )
                break
    if anaId2 == f"{anaId1}-agg":
        label = "ul"
    if anaId2 == anaId1:
        label = "ul"
    if label.startswith("-"):
        label = label[1:]
    if label == "???":
        p1 = anaId1.rfind("-")
        last = anaId1[p1+1:]
        if not last.isdigit() and not last in [ "eff" ]:
            label = last
    printPlotRatio ( f"have been asked to guess the label for {anaId1} re {anaId2}: {label}" )
    return label

def getCoords ( points : list[list], coord : str ) -> list:
    """ get only one coordinate of all points
    :param points: list of lists of points
    :param coord: e.g. "x"
    :returns: list of this coord
    """
    ret = []
    if type(points) == dict:
        return points[coord]
    for line in points:
        for pt in line:
            ret.append ( pt[coord] )
    return ret

def centerInterval ( vmin : float, vmax : float ) -> Tuple[float,float]:
    """ center the interval around 1.0, make sure the bigger interval is used in both directions
    :returns: vmin, vmax
    """
    d_upper, d_lower = vmax - 1.0, 1.0 - vmin
    if d_upper > d_lower:
        vmin = 1.0 - d_upper
    else:
        vmax = 1.0 + d_lower
    return ( vmin, vmax )


def _isOneDimensional ( content : dict ) -> bool:
    """ does this validation content describe a one-dimensional plot? """
    if not "meta" in content:
        return False
    meta = content["meta"]
    return meta is not None and len ( meta ) > 0 and "axes" in meta[0] \
            and not "y" in str ( meta[0]["axes"] )


def _delegateTo1DRatio ( contents : list, options : dict ) -> bool:
    """ if any of the contents belongs to a one-dimensional plot, hand the
    plotting over to plot1DRatio.
    :returns: True if the caller should return
    """
    if not any ( _isOneDimensional ( c ) for c in contents ):
        return False
    if "eul" in options:
        return True
    printPlotRatio ( "seems like a 1d plot, delegate to plot1DRatio",
                     "[plotRatio.py]" )
    import plot1DRatio
    plot1DRatio.draw ( options )
    return True


def _ratioOrNan ( numerator : float, denominator : float ) -> float:
    """ divide, returning nan if the denominator is not positive """
    if denominator > 0.:
        return numerator / denominator
    return float ( "nan" )


def _plotOutlinedLine ( px : list, py : list, color : str, label : str,
        linestyle : str = "-" ) -> None:
    """ draw an exclusion line with a white underlay """
    plt.plot ( px, py, color = "white", linestyle = linestyle,
               linewidth = 4, label = "" )
    plt.plot ( px, py, color = color, linestyle = linestyle,
               linewidth = 3, label = label )


def draw ( options : dict ) -> None:
    """ plot.
    :param options: a dictionary of various options:
    :option zmin: the minimum z value, e.g. .5
    :option zmax: the maximum z value, e.g. 1.7
    :option xlabel: label on x axis, default: x [GeV]
    :option ylabel: label on y axis, default: y [GeV]
    :option show: show plot in terminal
    :option comment: a possible comment to be added to the plot
    """
    analysis1 = options["analysis1"]
    analysis2 = options["analysis2"]
    valfile1 = options["valfile1"]
    valfile2 = options["valfile2"]
    dbpath = options["dbpath"]
    plt.clf()
    options = addDefaults ( options )
    contents = []
    topos = set()
    axis1, axis2 = None, None
    for valfile in valfile1.split(","):
        _ipath = getValidationDataPathName ( dbpath, analysis1, valfile, options["folder1"] )
        if _ipath is None:
            ## getValidationDataPathName already complained. name the
            ## missing file and skip it, so we dont end up plotting
            ## a ratio against an empty validation content.
            printPlotRatio ( f"meta 'axes' info is missing in {analysis1}/{options['folder1']}/{valfile} "
                             f"(validation file missing). Perhaps rerun validation?" )
            continue
        ipath1 = _ipath
        content = getValidationFileContent ( ipath1 )
        axis1 = '[[x, y], [x, y]]'
        if not "meta" in content or content["meta"] is None:
            printPlotRatio ( f"meta info is missing in {ipath1}. Perhaps rerun validation?" )
            #return
            # continue
            # sys.exit()
        else:
            if "axes" in content["meta"]:
                axis1 = content["meta"]["axes"]
            else:
                printPlotRatio ( f"meta 'axes' info is missing in {ipath1}. Perhaps rerun validation?" )
                printPlotRatio ( f"{dbpath} {analysis1} {valfile} {options['folder1']}" )
                #return
                # sys.exit()
        contents.append ( content )
        p1 = valfile.find("_")
        topos.add ( valfile[:p1] )
    if len ( contents ) == 0:
        printPlotRatio ( f"no validation data found for {analysis1}: {valfile1} ({options['folder1']}) -- cannot plot ratio." )
        return
    content1 = mergeValidationData ( contents )
    contents = []
    for valfile in valfile2.split(","):
        _ipath = getValidationDataPathName ( dbpath, analysis2, valfile, options["folder2"] )
        if _ipath is None:
            printPlotRatio ( f"meta 'axes' info is missing in {analysis2}/{options['folder2']}/{valfile} "
                             f"(validation file missing). Perhaps rerun validation?" )
            continue
        ipath2 = _ipath
        content = getValidationFileContent ( ipath2 )
        if not "meta" in content or content["meta"] is None:
            printPlotRatio ( f"meta info is missing in {ipath2}. Perhaps rerun validation?" )
        axis2 = axis1
        if "meta" in content and content["meta"] is not None and "axes" in content["meta"]:
            axis2 = content["meta"]["axes"]
        contents.append ( content )
    if len ( contents ) == 0:
        printPlotRatio ( f"no validation data found for {analysis2}: {valfile2} ({options['folder2']}) -- cannot plot ratio." )
        return
    # print ( f"[plotRatio] plotting ratio for {ipath1} vs {ipath2}" )
    content2 = mergeValidationData ( contents )
    ## the entries of each of the two validations that get compared here
    ## have to be based on the same k-factors
    checkKfactors ( content1.get ( "data", [] ), analysis1, valfile1 )
    checkKfactors ( content2.get ( "data", [] ), analysis2, valfile2 )
    if _delegateTo1DRatio ( [ content1, content2 ], options ):
        return

    xlabel, ylabel = options["xlabel"], options["ylabel"]
    if xlabel in [  None, "" ]:
       xlabel = "x [GeV]"
       # xlabel = "m$_{mother}$ [GeV]"
    if ylabel in [  None, "" ]:
       ylabel = "y [GeV]"
       # ylabel = "m$_{LSP}$ [GeV]"

    hasDebPkg()
    rs,effs={},{}
    noaxes = 0
    data1 = content1["data"]
    ul = "UL"
    if "eul" in options and options["eul"]==True:
        ul = "eUL"
    for point in data1:
        if not "axes" in point:
            noaxes+=1
            if noaxes < 5:
                f1 = ipath1.replace(dbpath,"")
                slhapoint = point["slhafile"].replace(".slha","")
                print ( f"INFO: no axes in {f1}:{slhapoint}" )
            if noaxes == 5:
                print ( " ... (more error msgs like these) " )
            continue
        axes_ = point["axes"]
        if axes_ is None:
            continue
            #print ( f"[plotRatio] the axis field is 'None' in {ipath1}. Will stop." )
            #sys.exit()
        axes = convertNewAxes ( axes_ )
        h = axisHash ( axes )
        # FIXME: "not 'UL'" is always False, so this never skips points
        if not "UL" and not "efficiency" in point:
            continue
        if "y" in point["axes"] and point["axes"]["x"]<point["axes"]["y"]:
            ul = None
            if "UL" in point:
                ul = point["UL"]
            # print ( f"[plotRatio] axes {axes_} list {axes} hash {h} ul {ul}" )
        if ul in point and point[ul] != None:
            point[ul] = evalStr ( point[ul] )
            rs[ h ] = point["signal"] / point[ ul ]
        if "efficiency" in point and point["efficiency"] != None:
            effs[ h ] = point["efficiency"]
            if options["SR"] != None:
                if "leadingDSes" in point:
                    effs[h]=float("nan")
                    for val,nam in point["leadingDSes"]:
                        if nam == options["SR"]:
                            effs[h]=val
                else:
                    printPlotRatio ( f"you specified SR {options['SR']} but no leadingDSes are in validation file {ipath1}. Perhaps rerun validation?", "[plotRatio.py]" )
                    return
                    # sys.exit()
        # uls[ h ] = point["signal" ] / point["UL"]

    err_msgs = 0

    data2 = content2["data"]
    points = []
    plotEfficiencies = options["efficiencies"]

    for point in data2:
        axes = convertNewAxes ( point["axes"] )
        if axes == None:
            continue
        h = axisHash ( axes )
        r1 = None
        eff1 = None
        if h in rs:
            r1 = rs[h]
        if h in effs:
            eff1 = effs[h]
        hasResult = False
        ul = "UL"
        if "eul2" in options and options["eul2"]==True:
            ul = "eUL"
        if not plotEfficiencies and r1 and r1>0. and ul in point and point[ul] != None:
            r2 = point["signal"] / point[ul]
            ratio = _ratioOrNan ( r1, r2 )
            # print ( f"masses:{axes[0],axes[1]} r={ratio} from r1,r2={r1,r2}" )
            #sys.exit()
            tpl = (axes[0],ratio )
            if len(axes)>1:
                tpl = (axes[0],axes[1],ratio )
            points.append ( tpl )
            hasResult = True
        if plotEfficiencies and eff1 and eff1>=0. and "efficiency" in point and options["SR"] is None: ## best SR!!
            eff2 = point["efficiency"]
            ratio = _ratioOrNan ( eff1, eff2 )
            points.append ( (axes[0],axes[1],ratio ) )
            hasResult = True
        if plotEfficiencies and eff1 and eff1>=0. and options["SR"] is not None:
            if not "leadingDSes" in point:
                continue
                #print ( f"[plotRatio.py] you specified SR {options['SR']} but no leadingDSes are in validation file {ipath2}. Perhaps rerun validation?" )
                #sys.exit()
            else:
                sr = options["SR"]
                eff2 = float("nan")
                for val,nam in point["leadingDSes"]:
                    if nam == sr:
                        eff2 = val
                ratio = _ratioOrNan ( eff1, eff2 )
                points.append ( (axes[0],axes[1],ratio ) )
                hasResult = True
        if not hasResult:
            err_msgs += 1
            if err_msgs < 3:
                errmsg = ""
                if "error" in point:
                    errmsg = f': {point["error"]}'
                printPlotRatio ( f"insufficient data to plot point {point['slhafile']}: {errmsg}" )

    if len(points) == 0 and ipath2 is not None:
        printPlotRatio ( f"found no legit points but {err_msgs} err msgs in {ipath2}" )
        return
        # sys.exit()

    points.sort()
    points = numpy.array ( points )
    if len(points)==0:
        return
    x = points[::,1].tolist()
    y = points[::,0].tolist()
    # coll = points[::,2].tolist()
    minx, maxx = min(x), max(x)
    miny, maxy = min(y), max(y)
    if options["xmax"]!=None:
        maxx = options["xmax"]
    if options["xmin"]!=None:
        minx = options["xmin"]
    if options["ymax"]!=None:
        maxy = options["ymax"]
    if options["ymin"]!=None:
        miny = options["ymin"]
    ranges = { "x": [ minx, maxx ], "y": [ miny, maxy ] }
    nx, ny = 250, 250
    if abs ( maxx - minx ) / ( maxx + minx ) < 1e-10:
        logger.error ( f"the x range seems to have zero length? x={x}" )
        return
    x_ = numpy.arange ( minx, maxx, ( maxx-minx) / nx )
    y_ = numpy.arange ( miny, maxy, ( maxy-miny) / ny )
    logScale = False
    if max(y) < 1e-10 and min(y) > 1e-40:
        logScale = True
        y_ = numpy.logspace ( numpy.log10(.3*min(y)), numpy.log10(3.*max(y)), ny )
    yx = numpy.array(list(itertools.product(y_,x_)) )
    x = yx[::,1]
    y = yx[::,0]
    dim = len(points[0])-1
    s = 0.35 # size
    if dim==1:
        x = yx[::,0]
        y = [0.]*len(x)
        s = 20.
    xpoints = points[::,0:2]
    vmin, vmax = options["zmin"], options["zmax"]
    if len(xpoints)<3:
        printPlotRatio ( f"only {len(xpoints)} points for griddata. not plotting" )
        return
    try:
        col = griddata ( xpoints, points[::,dim], yx, rescale=True )
    except QhullError as err:
        # QH6154 & co: the points are degenerate (e.g. coplanar), so that
        # no triangulation/interpolation is possible. Complain loudly,
        # skip this plot, and let the rest of runValidation.py carry on.
        stars = "*" * 80
        printPlotRatio ( f"{RED}{stars}" )
        printPlotRatio ( f"{RED}*** FATAL: cannot interpolate griddata for {ipath2}:" )
        printPlotRatio ( f"{RED}*** {err}" )
        printPlotRatio ( f"{RED}*** skipping this plot.{RESET}" )
        printPlotRatio ( f"{RED}{stars}{RESET}" )
        logger.error ( f"griddata failed for {ipath1} / {ipath2}: {err}" )
        return
    if err_msgs > 0:
        ntot = len( content2["data"] )
        printPlotRatio ( f"couldnt find data for {err_msgs}/{ntot} points" )

    #changed colormap to have discrete bins instead of continuous
    try:
        cm = matplotlib.cm.get_cmap('seismic')
    except AttributeError:
        cm = plt.colormaps["seismic"]
    plt.rc('text', usetex=True)
    # vmin,vmax= .5, 1.7
    if vmax is None or abs(vmax)<1e-5:
        vmax = min ( numpy.nanmax ( col )*1.03, 2.0 )
    if vmin is None: # or abs(vmin)<1e-5:
        vmin = abs ( numpy.nanmin ( col )*0.97 ) # - 1.0 )
    vmin, vmax = centerInterval ( vmin, vmax )

    #print ( "vmax", vmax )
    #if logScale:
    #    vmin = 1e-5
    #    vmax = 0.5
    if vmax > 5.:
        opts = { "norm": matplotlib.colors.LogNorm()  }
    else:
        opts = { "vmin": vmin, "vmax": vmax }

    plt.scatter ( x, y, s=s, c=col, marker="o", cmap=cm, **opts )
    ax = plt.gca()
    fig = plt.gcf()
    plt.ylabel ( ylabel, size=13 )
    plt.xlabel ( xlabel, size=13 )
    if logScale:
        ax.set_yscale("log")
        ax.set_ylim ( min(y)*.2, max(y)*5. )
    #ax.set_xticklabels(map(int,ax.get_xticks()), { "fontweight": "normal", "fontsize": 14 } )
    #if not logScale:
    #    ax.set_yticklabels(map(int,ax.get_yticks()), { "fontweight": "normal", "fontsize": 14 } )
    plt.rcParams.update({'font.size': 14})
    #plt.rcParams['xtick.labelsize'] = 14
    #plt.rcParams['ytick.labelsize'] = 14
    Dir=os.path.dirname ( ipath1 )
    Dir2=os.path.dirname ( ipath2 )
    # smsrootfile = Dir.replace("validation","sms.root" )
    # smsrootfile2 = Dir2.replace("validation","sms.root" )
    exclusionlines1 = Dir.replace( options["folder1"],"exclusion_lines.json" )
    exclusionlines2 = Dir2.replace( options["folder2"],"exclusion_lines.json" )
    analysis=Dir[ Dir.rfind("/")+1: ]
    topo = shortTxName ( list ( topos ) )
    stopos = []
    for t in topos:
        stopo = prettyDescriptions.prettyTxname ( t, outputtype="latex" ).replace("*","^{*}" )
        stopos.append ( stopo )
    stopo = "+".join ( stopos )
    if len(topos)==1:
        stopo = f"{''.join(topos)}: {stopo}"

    origAnaId = anaId = analysis1
    anaId = anaId.replace("-andre","")
    anaId = anaId.replace("-old","") # .replace("-eff","")
    # anaId = anaId.replace("-orig","")
    anaId2 = analysis2.replace("-andre","")
    anaId2 = anaId2.replace("-old","") # .replace("-eff","")
    anaId2l = anaId2.replace("-orig","") # .replace("-eff","")
    #title = "%s: $\\frac{\\mathrm{%s}}{\\mathrm{%s}}$" % ( topo, anaId, anaId2 )
    #if anaId2 == anaId:
    #    title = "ratio: %s, %s" % ( anaId, topo )
    title = options["title"]
    if title is None:
        if anaId2l in anaId:
            title = anaId2l
        if anaId in anaId2:
            title = anaId
    if "eul" in options and options["eul"]==True:
        if str ( options.get ( "expectationType", "" ) ).lower() == "apriori":
            title += " (pre-fit expected)"
        else:
            title += " (expected)"
    else:
        title += " (observed)"

    plt.title ( title )
    txStr = stopo
    if options["SR"] != None:
        txStr+=f' [{options["SR"]}]'
    plt.text(.03,.95,txStr,transform=fig.transFigure, fontsize=9 )
    dataMap = None
    if "meta" in content and "dataMap" in content["meta"]:
        dataMap = content["meta"]["dataMap"]
    axis = prettyDescriptions.prettyAxes ( list(topos)[0], axis1, dataMap ) #, outputtype="latex" )
    if getAxisType ( axis1 ) == "v2" and getAxisType ( axis2 ) == "v3":
        axis1 = axisV2ToV3 ( axis1 )
    if getAxisType ( axis1 ) == "v3" and getAxisType ( axis2 ) == "v2":
        axis2 = axisV2ToV3 ( axis2 )
    if type(axis2)==str:
        try:
            axis2 = eval(axis2)
        except Exception as e:
            pass
    if axis1 != axis2:
        printPlotRatio ( f"error, different axes: {axis1}!={axis2}" )
        # return
        # sys.exit()
    plt.text(.95,.95,axis,transform=fig.transFigure, fontsize=9,
            horizontalalignment="right" )
    # plt.title ( "$f$: %s, %s %s" % ( s_ana1.replace("-andre",""), topo, stopo) )
    if not logScale:
        plt.xlabel ( xlabel, fontsize=13 )
    plt.rc('text', usetex=True)
    if "052" in analysis:
      # label = "$\Delta m$(mother, daughter) [GeV]"
      label = "m$_{mother}$ - m$_{daughter}$ [GeV]"
    if not logScale:
        plt.ylabel ( ylabel, fontsize=13 )

    plt.colorbar()
    # plt.colorbar( format="%.1g" )
    el = []
    hasLegend = False
    axes = hasAxisInfo ( content1 )
    if axes in [ None, False ]: # search on
        axes = hasAxisInfo ( content2 )
    from smodels_utils.helper import various
    el1_expected, el2_expected = False, False
    if "eul" in options and options["eul"] == True:
        el1_expected = True
    if "eul2" in options and options["eul2"] == True:
        el2_expected = True
    for t in topos:
        el = various.getExclusionCurvesFor ( exclusionlines1, t, axes, ranges=ranges, expected = el1_expected )
        el2 = various.getExclusionCurvesFor ( exclusionlines2, t, axes, ranges=ranges, expected = el2_expected )
        label = "official exclusion"
        # label = anaId
        if hasLegend:
            label = ""
        if el2 == el: # if its exactly identical, then drop
            el2 = []
            #removing analysisID name for contour line
            #label += f"(+{anaId2})"
        if el is not None and t in el:
            for E in el[t]:
                hasLegend = True
                px = getCoords( E["points"], "x" )
                if type ( E["points"] ) == dict:
                    if "y" in E["points"]:
                        py = E["points"]["y"]
                    else:
                        py = px
                        px = [ 0. ] * len (py)
                elif "y" in E["points"][0][0]:
                    py = getCoords( E["points"], "y" )
                else:
                    py = px
                    px = [ 0. ] * len (py)
                _plotOutlinedLine ( px, py, "k", label )
                label = ""

        drawRedLines = False
        if "drawredlines" in options:
            drawRedLines = options["drawredlines"]
        if el2 != None and t in el2 and drawRedLines:
            for E in el2[t]:
                label = anaId2
                hasLegend = True
                if "points" in E:
                    E = E["points"]
                if type(E) == list:
                    for e in E:
                        px = [ p["x"]  for p in e ]
                        py = [ p["y"]  for p in e ]
                        _plotOutlinedLine ( px, py, "darkred", label )
                else:
                    label = ""
                    _plotOutlinedLine ( E["x"], E["y"], "darkred", label )
    smodels_root = f"{analysis}/{topo}.root"
    if os.path.exists ( smodels_root ):
        # the old ROOT-based reader has been removed; fall back to the
        # exclusion line stored in the validation content
        printPlotRatio ( f"warn: {smodels_root} does exist. Maybe switch to jsons?" )
    el2 = getSModelSExclusionFromContent ( content1 )
    printPlotRatio ( f"Found SModelS exclusion line with {len(el2)} points." )
    label="SModelS exclusion"
    for E in el2:
        hasLegend = True
        px = E["x"]
        _plotOutlinedLine ( px, E["y"], "grey", label )
        label=""

    figname = f'{analysis.replace( options["folder1"],"ratio" )}_{topo}_{intifyAxesTitle ( validationHelpers.getNiceAxes ( axes ) )}.png'
    output = options["output"]
    if output != None:
        figname = output.replace("@t", topo ).replace("@a1", anaId ).replace("@a2", anaId2 )
        figname = figname.replace( "@a",anaId )
        s_expected = "expected_" if el1_expected or el2_expected else ""
        figname = figname.replace( "@e", s_expected )
    sr = ""
    if options["SR"] != None:
        sr=f"_{options['SR']}"

    figname = figname.replace("@sr",sr)
    a1 = guessLabel ( options["label1"], origAnaId, anaId2, valfile,
                      content1 )
    a2 = guessLabel ( options["label2"], anaId2, anaId, valfile2,
                      content2 )

    line = f"$f$ = $r$({a1}) / $r$({a2})"
    if options["efficiencies"]:
        line = f"$f$ = eff({a1}) / eff({a2})"
    plt.text ( options["zlabel_offset"], .5, line, fontsize=13, rotation = 90,
               verticalalignment="center",
               horizontalalignment="center", transform=fig.transFigure)

    #text about no of SR in combined dataset
    # plt.text ( .97, .0222, "combination of 9 signal regions",
    #            transform = fig.transFigure, fontsize=10,
    #            horizontalalignment="right" )
    fbar,ferr,npoints =  numpy.nanmean(col), numpy.nanstd(col),len(col)-sum(numpy.isnan(col))
    label = f"$\\bar{{f}}={fbar:.2f}\\pm{ferr:.2f}$"
    n_digits = min ( 3, int ( - numpy.log10 ( ferr )) + 1 )
    x_pos = .97
    if n_digits > 3:
        label = f"$\\bar{{f}}={fbar:.{n_digits}f}\\pm{ferr:.{n_digits}f}$"
    plt.text ( x_pos, .025, label, transform=fig.transFigure, c="grey",
               fontsize=12, ha="right" )
    if options["comment"] not in [ None, "", "None" ]:
        plt.text ( .1, .025, options["comment"], transform=fig.transFigure,
                   c="grey", fontsize=12  )
    printPlotRatio ( f"Saving to {YELLOW}{figname}{RESET}" )
    if hasLegend:
        plt.legend()
    try:
        from smodels_utils.helper.various import pngMetaInfo
        metadata = pngMetaInfo()
        dpi = 300
        plt.savefig ( figname, dpi = dpi, metadata = metadata )
    except (RuntimeError,FileNotFoundError) as e:
        printPlotRatio ( f"error when calling savefig: {e}" )
        if "tex" in str(e).lower():
            printPlotRatio ( "consider loading/installing latex, eg via:" )
            # print ( f"ml load texlive/20210324-gcccore-10.2.0 # on the clip cluster" )
            print ( "ml load texlive/20220321-gcc-12.2.0 # on the clip cluster" )
            print ( "sudo apt install texlive dvipng # on debian based linux distros" )
            return
            # sys.exit()
    if options.get ( "addLogo", False ):
        from addLogoToPlots import addLogo
        addLogo ( figname, dpi = dpi )
    if options["show"]:
        from validationHelpers import showPlot
        showPlot ( figname )
        #plt.kittyPlot()
#        plt.show()
    if options["copy"]:
      cmd=f"cp {figname} ~/git/smodels.github.io/plots/"
      printPlotRatio ( f"{cmd}" )
      subprocess.getoutput ( cmd )
    if options["meta"]:
        updateRatiosFile ( figname, fbar, ferr )
    printPlotRatio ( f"ratio={fbar:.5f} +/- {ferr:.5f} (with {npoints} points)" )
    plt.clf()

def writeMDPage( copy : bool ) -> None:
    """ write the markdown page that lists all plots """
    with open("ratioplots.md","wt") as f:
        # f.write ( "# ratio plots on the upper limits, andre / suchi \n" )
        f.write ( "# ratio plots on the upper limits\n" )
        f.write ( f"as of {time.asctime()}\n\n" )
        # f.write ( "see also [best signal regions](bestSRs)\n\n" )
        f.write ( "| ratio plots | ratio plots |\n" )
        files = glob.glob("ratios_*.png" )
        files += glob.glob("atlas_*png" )
        files += glob.glob("cms_*png" )
        files += glob.glob("bestSR_*png" )
        files.sort()
        ctr = 0
        t0=time.time()-1592000000
        for ctr,i in enumerate( files ):
            src = f"https://smodels.github.io/plots/{i}"
            f.write ( f'| <img src="{src}?{int(t0)}" /> ' )
            if ctr % 2 == 1:
                f.write ( "|\n" )
        if ctr % 2 == 0:
            f.write ( " | |\n" )
    if copy:
        cmd = "cp ratioplots.md ~/git/smodels.github.io/plots/README.md"
        subprocess.getoutput ( cmd )

def main() -> None:
    import argparse
    argparser = argparse.ArgumentParser( description = "ratio plot" )
    argparser.add_argument ( "-v1", "--validationfile1",
            help="first validation file [THSCPM5_2EqMassAx_EqMassBx-100_EqMassCy*.py]",
            type=str, default="THSCPM5_2EqMassAx_EqMassBx-100_EqMassCy*.py" )
    argparser.add_argument ( "-v2", "--validationfile2",
            help="second validation file. If empty, then same as v1. [""]",
            type=str, default="" )
    argparser.add_argument ( "-a1", "--analysis1",
            help="first analysis name, like the directory name [ATLAS-SUSY-2013-09]",
            type=str, default="ATLAS-SUSY-2013-09" )
    argparser.add_argument ( "-a2", "--analysis2",
            help="second analysis name, like the directory name, if not specified then same as analysis1 [None]",
            type=str, default=None )
    argparser.add_argument ( "-l1", "--label1",
            help="label in the legend for analysis1, guess if None [None]",
            type=str, default=None )
    argparser.add_argument ( "-f1", "--folder1",
            help="validation folder name for analysis1 [validation]",
            type=str, default="validation" )
    argparser.add_argument ( "-f2", "--folder2",
            help="validation folder name for analysis2 [validation]",
            type=str, default="validation" )
    argparser.add_argument ( "--SR",
            help="plot ratio of efficiencies of this signal region. None = bestSR. Will turn on --efficiencies [None]",
            type=str, default=None )
    argparser.add_argument ( "-o", "--output",
            help="outputfile, the @x's get replaced [@eratios_@a_@t@sr.png]",
            type=str, default="@eratios_@a_@t@sr.png" )
    argparser.add_argument ( "-l2", "--label2",
            help="label in the legend for analysis2, guess if None [None]",
            type=str, default=None )
    argparser.add_argument ( "-yl", "--ylabel",
            help="label on the y axis, guess if None",
            type=str, default=None )
    argparser.add_argument ( "-xl", "--xlabel",
            help="label on the x-axis, guess if None",
            type=str, default=None )
    argparser.add_argument ( "--title",
            help="plot title, guess if None",
            type=str, default=None )
    argparser.add_argument ( "-z", "--zmin",
            help="minimum z value, None means auto [None]",
            type=float, default=None )
    argparser.add_argument ( "-Z", "--zmax",
            help="maximum Z value, None means auto [None]",
            type=float, default=None )
    argparser.add_argument ( "-x", "--xmin",
            help="minimum x value, None means auto [None]",
            type=float, default=None )
    argparser.add_argument ( "--zlabel_offset",
            help="offset of zlabel [.92]",
            type=float, default=.92 )
    argparser.add_argument ( "-X", "--xmax",
            help="maximum x value, None means auto [None]",
            type=float, default=None )
    argparser.add_argument ( "-y", "--ymin",
            help="minimum y value, None means auto [None]",
            type=float, default=None )
    argparser.add_argument ( "-Y", "--ymax",
            help="maximum y value, None means auto [None]",
            type=float, default=None )
    argparser.add_argument ( "--comment",
            help="add a comment to the plot [None]",
            type=str, default=None )
    argparser.add_argument ( "-d", "--dbpath",
            help="path to database [../../smodels-database/]", type=str,
            default="../../smodels-database/" )
    argparser.add_argument ( "-e1", "--eul", action="store_true",
            help="for the first analysis, use expected, not observed, upper limits" )
    argparser.add_argument ( "-e2", "--eul2", action="store_true",
            help="for the second analysis, use expected, not observed, upper limits" )
    argparser.add_argument ( "--expectationType", type=str, default="aposteriori",
            help="expectation type used for expected upper limits [aposteriori]" )
    argparser.add_argument ( "-e", "--efficiencies", action="store_true",
            help="plot ratios of efficencies of best SRs, not ULs" )
    argparser.add_argument ( "-c", "--copy", action="store_true",
            help="cp to smodels.github.io, as it appears in https://smodels.github.io/plots/" )
    argparser.add_argument ( "-s", "--show", action="store_true",
            help="show plot in terminal" )
    argparser.add_argument ( "-m", "--meta", action="store_true",
            help="produce the meta file ratios.txt" )
    argparser.add_argument ( "-l", "--addLogo", action="store_true",
            help="add the SModelS logo to the plot" )
    argparser.add_argument ( "--mdpage", action="store_true",
            help="produce the markdown page ratioplots.md" )
    argparser.add_argument ( "-p", "--push", action="store_true",
            help="commit and push to smodels.github.io, as it appears in https://smodels.github.io/plots/" )
    args = argparser.parse_args()
    if args.SR != None:
        args.efficiencies = True
    if args.analysis2 in [ None, "", "None" ]:
        args.analysis2 = args.analysis1
    if not "_" in args.validationfile1:
        args.validationfile1 = f"{args.validationfile1}_2EqMassAx_EqMassBy.py"
    if not args.validationfile1.endswith ( ".py" ):
        args.validationfile1 += ".py"

    valfiles = [ args.validationfile1 ]
    for valfile1 in valfiles:
        valfile2 = args.validationfile2
        if valfile2 in [ "", "none", "None", None ]:
            valfile2 = valfile1
        if not "_" in valfile2:
            valfile2 = f"{valfile2}_2EqMassAx_EqMassBy.py"
        args.valfile1 = valfile1
        args.valfile2 = valfile2
        draw ( vars(args) )

    if args.mdpage:
        writeMDPage( args.copy )

    cmd = "cd ~/git/smodels.github.io/; git commit -am 'automated commit'; git push"
    o = ""
    if args.push:
        printPlotRatio ( f"now performing {cmd}: {o}" )
        o = subprocess.getoutput ( cmd )
    else:
        if args.copy:
            printPlotRatio ( f"now you could do:\n{cmd}: {o}" )

if __name__ == "__main__":
    main()
