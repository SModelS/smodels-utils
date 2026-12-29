#!/usr/bin/env python3

"""
.. module:: plotBestSRs.py
   :synopsis: plot of the best (expected) signal region per point.

    For each point of the validation data, the signal region with the
    highest signal strength is determined and drawn as a scatter plot,
    with one color per signal region.
"""

from smodels_utils.plotting import mpkitty as plt
import glob, os, subprocess, sys, time
import numpy
import warnings

from smodels_utils.helper.various import getPathName, getValidationDataPathName, \
        getExclusionCurvesFor, pngMetaInfo
from smodels_utils.helper import prettyDescriptions
from smodels_utils.helper.terminalcolors import *
from validation.validationHelpers import getValidationFileContent, shortTxName, \
       mergeExclusionLines, mergeValidationData, widthOfStableParticles, \
       prettyAxes, intifyAxesTitle
from plottingFuncs import getAxisRange, filterWithinRanges
from addLogoToPlots import addLogo

from typing import Any, Dict, List, Optional, Tuple, Union

__all__ = [ "plot" ]

warnings.simplefilter("ignore")

def _print ( msg : str ) -> None:
    """ print a message, prefixed with the module label """
    print ( f"[plotBestSRs] {msg}" )

def convertNewAxes ( newa : Union[list,dict] ) -> Optional[list]:
    """ convert new-style axes (a dict, e.g. { 'x': 600., 'y': 695. }) to
    the old list representation, in inverted order, e.g. [ 695., 600. ]

    :param newa: the axes, as a list or a dict with 'x', 'y', 'z' keys
    :returns: the axes as an inverted list, None if not convertible
    """
    if len ( newa ) == 0:
        return None
    if isinstance ( newa, list ):
        return list ( newa )[::-1]
    if isinstance ( newa, dict ) and "x" in newa:
        axes = [ newa["x"] ]
        for key in ( "y", "z" ):
            if key in newa:
                axes.append ( newa[key] )
        return axes[::-1] ## invert
    _print ( f"cannot convert axis {newa}" )
    return None

def fetchContent ( validationfiles : str, dbpath : str,
        analysis : str, validationfolder : str = "validation" ) -> Optional[dict]:
    """ fetch and merge the contents of the validation files

    :param validationfiles: comma-separated list of validation file names
    :param dbpath: path to the database
    :param analysis: name of the analysis
    :param validationfolder: name of the folder in the analysis directory
                             that stores the validation files
    :returns: dict with the keys "data", "line", "txnames", "axis", and
              "options"; None if no sms path could be found
    """
    lines, contents, txnames = [], [], []
    axisv = None
    options : Dict[str,str] = {}
    smspath = getPathName ( dbpath, analysis, None )
    if smspath is None:
        _print ( "got no sms path: returning" )
        return None
    eljson = os.path.join ( smspath, "exclusion_lines.json" )
    for validationfile in validationfiles.split ( "," ):
        if not "_" in validationfile:
            validationfile = f"{validationfile}_2EqMassAx_EqMassBy.py"
        if "_combined" in validationfile:
            _print ( f"weird validationfile is {validationfile}, ie with "
                     f"'combined' in the file name. You sure it is the right one?" )
        ipath = getValidationDataPathName ( dbpath, analysis, validationfile,
                validationfolder )
        _print ( f"querying {ipath}" )
        p1 = validationfile.find ( "_" )
        topo = validationfile[:p1]
        txnames.append ( topo )
        content = getValidationFileContent ( ipath )
        contents.append ( content )
        meta = content.get ( "meta" )
        if not isinstance ( meta, dict ):
            continue
        if "axes" in meta:
            axisv = meta["axes"]
            if os.path.exists ( eljson ):
                ll = getExclusionCurvesFor ( eljson, topo, meta["axes"] )
                if ll is not None:
                    if topo in ll:
                        lines.append ( ll[topo] )
                    else:
                        _print ( f"{topo} is not in lines? {ll}" )
        if "style" in meta:
            options["style"] = meta["style"]
    merged = mergeValidationData ( contents )
    return { "data": merged["data"], "line": mergeExclusionLines ( lines ),
             "txnames": txnames, "axis": axisv, "options": options }

def isWithinValue ( value : float, maxvalue : Optional[float] ) -> bool:
    """ is <value> below the upper bound <maxvalue>? No bound means always
    true; non-numeric values (e.g. the 'stable' placeholder) are not filtered """
    if maxvalue is None:
        return True
    try:
        return value <= maxvalue
    except TypeError:
        return True

def getBestSRs ( data : List[dict], max_x : Optional[float],
        max_y : Optional[float], rank : int ) -> List[dict]:
    """ get a list of dictionaries of signal regions, None for no result

    :param data: the validation data points
    :param max_x: upper bound on x, None for no bound
    :param max_y: upper bound on y, None for no bound
    :param rank: get best (rank=1), or second best, or ...
    :returns: list of dicts with the keys "x", "y", and "SR"
    """
    bestSRs : List[dict] = [] # a list of dictionaries of x, y, SR
    skipped, err = 0, None # we also count the number of error points

    for point in data:
        hasError = "error" in point
        if hasError:
            skipped += 1
            err = point["error"]
        axes = convertNewAxes ( point.get ( "axes" ) ) \
               if point.get ( "axes" ) is not None else None
        if axes is None:
            continue
        if not isWithinValue ( axes[1], max_x ) or \
                not isWithinValue ( axes[0], max_y ):
            continue
        if hasError:
            ## an error point still marks the coordinate, but has no result
            bestSRs.append ( { "x": axes[1], "y": axes[0], "SR": None } )
            continue
        ds = point["dataset"]
        if rank == 0:
            _print ( "you specified a rank of zero. The rank is one-indexed, "
                     "did you mean rank=1?" )
            sys.exit()
        if "StatModel" in point:
            # seems like we are in a combination
            bestSRs.append ( { "x": axes[1], "y": axes[0],
                               "SR": point["StatModel"] } )
            continue
        if rank > 1:
            if not "leadingDSes" in point:
                continue
            if len ( point["leadingDSes"] ) < rank:
                _print ( f"you want to plot the {rank}th entry, but we only "
                         f"have {len(point['leadingDSes'])} entries. Consider "
                         f"cranking up keepTopNSRs in the validation ini file "
                         f"and rerun validation." )
            ds = point["leadingDSes"][rank-1][1]
        bestSRs.append ( { "x": axes[1], "y": axes[0], "SR": ds } )
    if skipped > 0:
        _print ( f"skipped {skipped}/{len(data)} points: {err}" )
    return bestSRs

def countSignalRegions ( bestSRs : Optional[List[dict]] ) -> dict:
    """ count how often each signal region appears

    :param bestSRs: list of dicts with the key "SR"
    :returns: dictionary mapping the signal region names to their counts
    """
    counts : dict = {}
    if bestSRs is None:
        return counts
    for bestSR in bestSRs:
        srname = bestSR["SR"]
        counts[ srname ] = counts.get ( srname, 0 ) + 1
    return counts

def getListOfColors ( defcolors : Union[None,list,str], nr : int ) -> List[str]:
    """ get the list of colors we will be using.

    :param defcolors: user-specified colors, as list or comma-separated
                      string; None for our defaults
    :param nr: the number of colors we will be needing
    :returns: list of <nr> color names
    """
    colors : List[str] = []
    if defcolors is None: # here are our defaults
        colors = [ "r", "g", "b", "c", "m", "y",
                   "navy", "teal", "maroon", "coral", "lime", "aqua",
                   "indigo", "wheat" ]
    else:
        colors = defcolors.split ( "," ) if isinstance ( defcolors, str ) \
                 else list ( defcolors )
        colors = [ c.replace ( "'", "" ).replace ( '"', "" ) for c in colors ]
    if len ( colors ) < nr:
        colors += [ "k" ] * ( nr - len ( colors ) )
    return colors[:nr]

def getListOfSignalRegions ( srcounts : dict, nmax : int ) -> List[str]:
    """ get the ordered list of signal regions we actually wish to plot, i.e.
        the <nmax> most prominent ones

    :param srcounts: dictionary mapping the signal regions to their counts
    :param nmax: maximum number of signal regions to return
    :returns: list of the <nmax> most frequent signal regions
    """
    inverted : dict = {} # a dictionary of counts, with signal regions as values
    for srname, count in srcounts.items():
        if srname is None:
            continue
        inverted.setdefault ( count, [] ).append ( srname )
    regions : List[str] = []
    for count in sorted ( inverted.keys(), reverse = True ): ## go downwards
        regions.extend ( inverted[count] )
        if len ( regions ) >= nmax:
            return regions[:nmax]
    return regions

def _stableToWidth ( y : Union[float,str] ) -> float:
    """ map the 'stable' placeholder to the width we plot for stable particles """
    if y == "stable":
        return widthOfStableParticles
    return y

def fetchPoints ( bestSRs : Optional[List[dict]],
        region : Optional[str] ) -> Tuple[list,list]:
    """ fetch the coordinates of the points that have <region> as the
        best signal region.

    :param bestSRs: list of dicts with the keys "x", "y", "SR"
    :param region: the signal region to fetch, None for the no-result points
    :returns: tuple ( x_coordinates, y_coordinates )
    """
    xs, ys = [], [] # that will be the coordinates
    if bestSRs is None:
        return xs, ys
    for point in bestSRs:
        if point["SR"] != region:
            continue
        xs.append ( point["x"] )
        ys.append ( _stableToWidth ( point["y"] ) )
    return xs, ys

def fetchAllOtherPoints ( bestSRs : Optional[List[dict]],
        regions : List[str] ) -> Tuple[list,list]:
    """ fetch the coordinates of all points *not* in <regions>

    :returns: tuple ( x_coordinates, y_coordinates )
    """
    xs, ys = [], [] # that will be the coordinates
    if bestSRs is None:
        return xs, ys
    for point in bestSRs:
        if point["SR"] in regions or point["SR"] is None:
            continue
        xs.append ( point["x"] )
        ys.append ( _stableToWidth ( point["y"] ) )
    return xs, ys

def _updateExtrema ( miny : float, maxy : float, ys : list ) -> Tuple[float,float]:
    """ extend the y extrema by the values in <ys> """
    return min ( ys + [ miny ] ), max ( ys + [ maxy ] )

def _removeDuplicateLegendEntries () -> None:
    """ drop all but the first occurrence of each legend entry, then draw
    the legend """
    handles, labels = plt.gca().get_legend_handles_labels()
    i = 1
    while i < len ( labels ):
        if labels[i] in labels[:i]:
            del ( labels[i] )
            del ( handles[i] )
        else:
            i += 1
    plt.legend ( handles, labels, loc = "upper left" )

def rankDescription ( rank : int ) -> str:
    """ describe a rank in words, e.g. 1 -> 'best', 2 -> 'second' """
    if rank == 2:
        return "second"
    if rank == 3:
        return "third"
    if rank > 3:
        return f"{rank}nth"
    return "best"

def _outputFileName ( outputfile : str, analysis : str, txnames : list,
        rank : int ) -> str:
    """ construct the output file name from the template, replacing @a
    (analysis), @t (topology), and @r (rank); integer-valued masses in
    the name are trimmed, e.g. '695.0' becomes '695' """
    topo = shortTxName ( txnames )
    fname = outputfile.replace ( "@a", analysis ).replace ( "@t", topo )
    fname = fname.replace ( "@r", rankDescription ( rank ) )
    return intifyAxesTitle ( fname )

plotDefaults : Dict[str,Any] = {
    ## path to database
    "dbpath": "../../smodels-database/",
    ## analysis to consider
    "analysis": "CMS-SUS-16-050-eff",
    ## T*.py files, comma separated
    "validationfiles": "T2tt_2EqMassAx_EqMassBy.py",
    ## upper bound on the x axis, None for the range in the ini file
    "max_x": None,
    ## upper bound on the y axis, None for the range in the ini file
    "max_y": None,
    ## name of outputfile, using @a, @t, and @r to stand for
    ## analysis, topology, and rank, respectively; None means
    ## './<validationfolder>/@rSR_@a_@t.png'
    "outputfile": None,
    ## folder in the analysis directory that stores the validation files
    "validationfolder": "validation",
    ## user-specified colors, None for defaults
    "defcolors": None,
    ## draw best (rank=1), or second best, or ...
    "rank": 1,
    ## maximum number of SRs to draw
    "nmax": 6,
    ## show plot in the terminal (kitty only)
    "show": False,
    ## if given, use its axes description on the plot
    "validationPlot": None,
    ## description of the axes, printed in the top right corner; if
    ## given, it overrides the one extracted from 'validationPlot'
    "axesLabel": None,
    ## if true, stamp the SModelS logo in the bottom left corner
    "logo": False,
}

def _completeParams ( params : Optional[dict] ) -> dict:
    """ complete the parameter dictionary <params>, i.e. fill up missing
    entries with the defaults in plotDefaults; unknown keys are reported
    and dropped.

    :param params: caller-specified parameters, None for all defaults
    :returns: a complete parameter dictionary
    """
    ret = dict ( plotDefaults ) ## work on a copy, do not touch plotDefaults
    if params is None:
        return ret
    for key, value in params.items():
        if key not in ret:
            _print ( f"unknown parameter '{key}', ignoring it" )
            continue
        ret[ key ] = value
    return ret

def plot( params : Optional[dict] = None ) -> Optional[str]:
    """ plot the best signal region per validation point.

    The parameters are given as a (possibly incomplete) dictionary of
    the keys of plotDefaults; missing entries are filled in with the
    defaults found there.

    :param params: dictionary of parameters, a subset of the keys of
     plotDefaults: 'dbpath' (path to database), 'analysis' (analysis to
     consider), 'validationfiles' (T*.py files, comma separated),
     'max_x' (upper bound on the x axis, None for the range in the ini
     file), 'max_y' (upper bound on the y axis, None for the range in
     the ini file), 'outputfile' (name of outputfile, using @a, @t, and
     @r to stand for analysis, topology, and rank, respectively; None
     defaults to './<validationfolder>/@rSR_@a_@t.png'), 'defcolors'
     (user-specified colors, None for defaults), 'rank'
     (draw best (rank=1), or second best, or ...), 'nmax' (maximum SRs
     to draw, 6 by default), 'show' (show plot in the terminal, kitty
     only), 'validationfolder' (name of the folder in the analysis
     directory that stores the validation files), 'validationPlot' (if
     given, use its axes description on the
     plot), 'axesLabel' (description of the axes, printed in the top
     right corner; if given, it overrides the one extracted from
     'validationPlot'), 'logo' (if true, stamp the SModelS logo in the
     bottom left corner)
    :returns: the name of the file written, or None if nothing was plotted
    """
    params = _completeParams ( params )
    dbpath : str = params["dbpath"]
    analysis : str = params["analysis"]
    validationfiles : str = params["validationfiles"]
    max_x : Optional[float] = params["max_x"]
    max_y : Optional[float] = params["max_y"]
    outputfile : Optional[str] = params["outputfile"]
    validationfolder : str = params["validationfolder"]
    if outputfile is None: ## per default, store the plot in the validation folder
        outputfile = f"./{validationfolder}/@rSR_@a_@t.png"
    defcolors : Union[None,list,str] = params["defcolors"]
    rank : int = params["rank"]
    nmax : int = params["nmax"]
    show : bool = params["show"]
    validationPlot : Optional[Any] = params["validationPlot"]
    axesLabel : Optional[str] = params["axesLabel"]
    logo : bool = params["logo"]
    plt.clf()
    content = fetchContent ( validationfiles, dbpath, analysis,
             validationfolder )
    if content is None:
        _print ( "got no content: returning" )
        return None
    xr = getAxisRange ( content["options"], "xaxis" ) if max_x is None else None
    yr = getAxisRange ( content["options"], "yaxis" ) if max_y is None else None
    data, line = content["data"], content["line"]
    txnames = content["txnames"]
    bestSRs = getBestSRs ( data, max_x, max_y, rank )
    srcounts = countSignalRegions ( bestSRs )
    colors = getListOfColors ( defcolors, min ( len ( srcounts ), nmax ) )
    regions = getListOfSignalRegions ( srcounts, nmax )
    miny, maxy = float ( "inf" ), -float ( "inf" )
    for color, region in zip ( colors, regions ): ## lets do it!
        # lets make the scatter plot for color #color
        xs, ys = fetchPoints ( bestSRs, region )
        xs, ys = filterWithinRanges ( { "x": xs, "y": ys }, xr, yr )
        plt.scatter ( xs, ys, s=25, c=[ color ]*len(xs), label=region )
        miny, maxy = _updateExtrema ( miny, maxy, ys )
    if numpy.isinf ( maxy ):
        _print ( "we have no finite points??" )
        return None
    xs, ys = fetchAllOtherPoints ( bestSRs, regions )
    xs, ys = filterWithinRanges ( { "x": xs, "y": ys }, xr, yr )
    miny, maxy = _updateExtrema ( miny, maxy, ys )
    if len(xs)>0:
        plt.scatter ( xs, ys, s=25, c=[ "k" ]*len(xs), label="others" )
    # plot also the points with no result
    xs, ys = fetchPoints ( bestSRs, None )
    xs, ys = filterWithinRanges ( { "x": xs, "y": ys }, xr, yr )
    plt.scatter ( xs, ys, s=2, c=[ "grey" ]*len(xs), label="no result" )
    miny, maxy = _updateExtrema ( miny, maxy, ys )

    _removeDuplicateLegendEntries()
    if line != None:
        plt.plot ( line["x"], line["y"], linewidth=3, color="white" )
        plt.plot ( line["x"], line["y"], linewidth=1, color="black" )
    plt.xlabel ( "x [GeV]" )
    plt.ylabel ( "y [GeV]" )
    if miny>1e-30 and maxy<1e-1:
        # the y axis seems to be widths
        ax = plt.gca()
        ax.set_yscale('log')
        ax.set_ylim ( miny*.2, maxy*5. )
    ttl = "Best Signal Region"
    if rank > 1:
        ttl = f"{rankDescription ( rank )} best SR"
    ananame = analysis.replace("-eff","")
    axis = "???"
    if axesLabel != None:
        axis = axesLabel
    elif validationPlot != None:
        axis = prettyAxes ( validationPlot )
    ## render integer-valued masses as integers, e.g. '695.0' -> '695'
    axis = intifyAxesTitle ( axis )
    fig = plt.gcf()
    plt.text(.95,.975,axis,transform=fig.transFigure, fontsize=9,
            horizontalalignment="right" )
    plt.title ( f"{ttl}, {ananame}" )
    txStr = prettyDescriptions.prettyTxname ( txnames[0], outputtype="latex" ).replace("*","^{*}" )
    plt.text(.03,.975,txStr,transform=fig.transFigure, fontsize=9 )
    _print ( f"plotting {analysis} ({shortTxName ( txnames )})" )
    fname = _outputFileName ( outputfile, analysis, txnames, rank )
    outdir = os.path.dirname ( fname )
    if outdir and not os.path.exists ( outdir ):
        os.makedirs ( outdir )
    _print ( f"saving to {YELLOW}{fname}{RESET}" )
    metadata = pngMetaInfo()
    dpi = 300
    plt.savefig ( fname, dpi = dpi, metadata = metadata )
    if logo:
        addLogo ( fname, dpi = dpi )
    if show:
        from validationHelpers import showPlot
        showPlot ( fname )
        # plt.kittyPlot()
    plt.clf()
    return fname

def writeBestSRs ( push : bool = False ) -> None:
    """ write the markdown page bestSRs.md, listing all bestSR plots

    :param push: if true, also commit and push to smodels.github.io
    """
    Dir = "../../smodels.github.io/plots/"
    files = sorted ( glob.glob ( f"{Dir}bestSR*png" ) )
    topos = set()
    for f in files:
        p = f.rfind ( "_" )
        topos.add ( f[p+1:-4] )
    with open ( f"{Dir}bestSRs.md", "wt" ) as g:
        g.write ( "# plots of best expected signal regions\n" )
        g.write ( f"as of {time.asctime()}\n" )
        g.write ( "checkout also the [ratio plots](README.md)\n" )
        for topo in sorted ( topos ):
            g.write ( f"\n## Topology: {topo}\n\n" )
            g.write ( "| andre | suchi |\n" )
            for f in files:
                src = f.replace ( Dir, "" )
                if not topo in src:
                    continue
                g.write ( f'| <img src="{src}" /> ' )
            g.write ( "|\n" )
    cmd = "cd ../../smodels.github.io/; git commit -am 'automated commit' ; git push"
    o = subprocess.getoutput ( cmd ) if push else ""
    _print ( f"cmd {cmd}: {o}" )

def _copyPlot ( fname : Optional[str] ) -> None:
    """ copy the plot to the smodels.github.io plots folder """
    if fname is None:
        _print ( "got no file name, not copying" )
        return
    cmd = f"cp {fname} ../../smodels.github.io/plots/"
    o = subprocess.getoutput ( cmd )
    _print ( f"cmd {cmd}: {o}" )

def main() -> None:
    """ command line interface.

    .. code-block::

        >>> ./plotBestSRs.py -d ../../smodels-database -a CMS-SUS-21-002-eff -v TChiWZ_2EqMassAx_EqMassBy.py -r 2
    """
    import argparse
    argparser = argparse.ArgumentParser(
            description = "plot of best (expected) signal region per point" )
    argparser.add_argument ( "-d", "--dbpath",
            help=f"path to database [{plotDefaults['dbpath']}]",
            type=str, default=plotDefaults["dbpath"] )
    argparser.add_argument ( "-x", "--max_x",
            help="upper bound on x axis [None]",
            type=float, default=plotDefaults["max_x"] )
    argparser.add_argument ( "-y", "--max_y",
            help="upper bound on y axis [None]",
            type=float, default=plotDefaults["max_y"] )
    argparser.add_argument ( "-r", "--rank",
            help=f"which rank (one-indexed) to draw, e.g. leading signal region, or second, or ... [{plotDefaults['rank']}]",
            type=int, default=plotDefaults["rank"] )
    argparser.add_argument ( "-n", "--nmax",
            help=f"maximum numbers of SRs [{plotDefaults['nmax']}]",
            type=int, default=plotDefaults["nmax"] )
    argparser.add_argument ( "-a", "--analysis",
            help=f"analysis name, like the directory name [{plotDefaults['analysis']}]",
            type=str, default=plotDefaults["analysis"] )
    argparser.add_argument ( "-C", "--colors",
            help="specify colors, as string with commas, e.g. 'r,g,b' [None]",
            type=str, default=plotDefaults["defcolors"] )
    argparser.add_argument ( "-v", "--validationfiles",
            help=f"validation file(s), comma separated within string [{plotDefaults['validationfiles']}]",
            type=str, default=plotDefaults["validationfiles"] )
    argparser.add_argument ( "-o", "--outputfile",
            help="output file, replacing @a and @t with analysis and topo name; per default stored in the validation folder ['./<validationfolder>/@rSR_@a_@t.png']",
            type=str, default=plotDefaults["outputfile"] )
    argparser.add_argument ( "-f", "--validationfolder",
            help=f"folder in the analysis directory that stores the validation files [{plotDefaults['validationfolder']}]",
            type=str, default=plotDefaults["validationfolder"] )
    argparser.add_argument ( "-A", "--axesLabel",
            help="description of the axes, printed in the top right corner; overrides the one from the validation plot [None]",
            type=str, default=plotDefaults["axesLabel"] )
    argparser.add_argument ( "-l", "--logo", action="store_true",
            help=f"stamp the SModelS logo in the bottom left corner of the plot [{plotDefaults['logo']}]" )
    argparser.add_argument ( "-D", "--default", action="store_true",
            help="default run on arguments. currently set to be the exo 13 006 plots" )
    argparser.add_argument ( "-s", "--show", action="store_true",
            help="show plot, after plotting" )
    argparser.add_argument ( "-c", "--copy", action="store_true",
            help="cp to smodels.github.io, as it appears in https://smodels.github.io/plots/" )
    argparser.add_argument ( "-p", "--push", action="store_true",
            help="commit and push to smodels.github.io, as it appears in https://smodels.github.io/plots/" )
    args = argparser.parse_args()
    if not args.default and not args.analysis.endswith ( ( "-eff", "-ma5", "-agg", "-adl" ) ):
        _print ( "warning, analysis name does not end with -eff or some such, might be an error" )
    if args.default:
        analyses = [ "CMS-EXO-13-006-andre", "CMS-EXO-13-006-eff" ]
        valfiles = [ "THSCPM1b_2EqMassAx_EqWidthAy.py",
                     "THSCPM3_2EqMassAx_EqMassBy**.py", "THSCPM4_*.py",
                     "THSCPM5_2EqMassAx_EqMassBx-100_EqMassCy*.py",
                     "THSCPM6_EqMassA__EqmassAx_EqmassBx-100_Eqma*.py",
                     "THSCPM8_2EqMassAx*.py", "THSCPM2b_*.py" ]
        for ana in analyses:
            for valfile in valfiles:
                print ( f"[plotBestSRs:default] now drawing {ana}:{valfile}" )
                fname = plot ( { "dbpath": args.dbpath, "analysis": ana,
                                 "validationfiles": valfile,
                                 "max_x": args.max_x, "max_y": args.max_y,
                                 "outputfile": args.outputfile,
                                 "validationfolder": args.validationfolder,
                                 "defcolors": args.colors,
                                 "rank": args.rank, "nmax": args.nmax,
                                 "show": args.show,
                                 "axesLabel": args.axesLabel,
                                 "logo": args.logo } )
                if args.copy:
                    _copyPlot ( fname )
    else:
        fname = plot ( { "dbpath": args.dbpath, "analysis": args.analysis,
                         "validationfiles": args.validationfiles,
                         "max_x": args.max_x, "max_y": args.max_y,
                         "outputfile": args.outputfile,
                         "validationfolder": args.validationfolder,
                         "defcolors": args.colors,
                         "rank": args.rank, "nmax": args.nmax,
                         "show": args.show,
                         "axesLabel": args.axesLabel,
                         "logo": args.logo } )
        if args.copy:
            _copyPlot ( fname )
    if args.copy:
        writeBestSRs ( args.push )

if __name__ == "__main__":
    main()
