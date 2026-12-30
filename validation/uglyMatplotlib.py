#!/usr/bin/env python3

"""
.. module:: uglyMatplotlib
   :synopsis: Main method for creating ugly plots, matplotlib version

.. moduleauthor:: Wolfgang Waltenberger

"""

import logging,os,sys,numpy,random,copy,shutil
#sys.path.append('../')
from array import array
import math
from itertools import cycle
import matplotlib.text as mtext
from matplotlib.legend_handler import HandlerBase
logger = logging.getLogger(__name__)
from smodels.base.physicsUnits import fb, GeV, pb
from smodels.experiment import expAuxiliaryFuncs
from smodels_utils.dataPreparation.massPlaneObjects import MassPlane
from smodels_utils.helper.prettyDescriptions import prettyTxname
from plottingFuncs import getGridPoints, yIsLog, getFigureUrl, \
         getDatasetDescription, getAxisRange, isWithinRange, \
         filterWithinRanges
from validationHelpers import widthOfStableParticles, getAxisType, prettyAxes, \
        intifyAxesTitle, evalStr

try:
    from smodels.theory.auxiliaryFunctions import unscaleWidth,rescaleWidth
except:
    pass

class BracketedTuple ( tuple ):
    """ tuple of legend handles; the last member is drawn wrapped in
        parentheses (see HandlerBracketedTuple) """
    pass

class HandlerBracketedTuple ( HandlerBase ):
    """ legend handler for BracketedTuple: draws the artists of the tuple
        side by side, the second one wrapped in parentheses, e.g. "o (o)" """
    def create_artists ( self, legend, orig_handle, xdescent, ydescent,
            width, height, fontsize, trans ):
        handler_map = legend.get_legend_handler_map()
        handles = orig_handle
        ## four slots: handle 1, "(", handle 2, ")"
        ndivide = len(handles) + 2
        pad = legend.borderpad * fontsize
        slot = ( width - pad * (ndivide-1) ) / ndivide
        artists = []
        for i, h in enumerate ( handles ):
            ## handle i sits in slot 2*i, leaving the odd slots for brackets
            handler = legend.get_legend_handler ( handler_map, h )
            artists.extend ( handler.create_artists ( legend, h,
                    xdescent - 2*i*(slot+pad), ydescent, slot, height,
                    fontsize, trans ) )
        ## the brackets around the second handle
        for slotidx, txt in [ ( 1, "(" ), ( 3, ")" ) ]:
            t = mtext.Text ( slotidx*(slot+pad) + slot/2., height/2., txt,
                    ha="center", va="center" )
            t.set_transform ( trans )
            t.set_fontsize ( fontsize * .9 )
            artists.append ( t )
        return artists

def iterBoxes ( box ):
    """ recursively yield an offset box and all of its children """
    yield box
    for c in getattr ( box, "get_children", lambda: [] )():
        yield from iterBoxes ( c )

def drawSModelSExclusionLines ( goodpts : list, exppoints : list,
        options : dict ):
    """ draw the SModelS exclusion contours the same way as in the pretty
        plots: the observed exclusion as a solid blue line, the expected
        exclusion as a dotted blue line
    :param goodpts: list of dicts with x, y, r of the good points
    :param exppoints: list of dicts with x, y, r (expected), may be empty
    """
    import matplotlib.pylab as plt
    import numpy as np
    def buildT ( pts : list ):
        """ build the interpolated r-matrix over the grid, given the points """
        xs = sorted ( set ( t["x"] for t in pts ) )
        ys = sorted ( set ( t["y"] for t in pts ) )
        Z = {}
        for t in pts:
            Z.setdefault ( t["x"], {} ) [ t["y"] ] = t["r"]
        T = np.array ( [ [ Z[x][y] if x in Z and y in Z[x] else float("nan")
                           for x in xs ] for y in ys ] )
        from prettyMatplotlib import interpolateOverMissing
        T = interpolateOverMissing ( xs, ys, T, float("nan"), "cubic" )
        return xs, ys, T
    if len ( goodpts ) < 4:
        return
    try:
        xs, ys, T = buildT ( goodpts )
        ## sit on top of the points (markers have zorder 3-6, the official
        ## curves 7-8), and draw them slightly transparent
        plt.contour ( xs, ys, T, colors="blue", levels=[1.], linewidths=2,
                      zorder=10, alpha=.8 )
        plt.plot ( [-1,-1], [0,0], c="blue", linewidth=2,
                   label="exclusion (SModelS)" )
        if options["drawExpected"] and len ( exppoints ) >= 4:
            exs, eys, eT = buildT ( exppoints )
            if not np.all ( np.isnan ( eT ) ):
                plt.contour ( exs, eys, eT, colors="blue", levels=[1.],
                              linewidths=1, linestyles="dotted",
                              zorder=10, alpha=.7 )
                plt.plot ( [-1,-1], [0,0], c="blue", linewidth=1,
                           linestyle="dotted", label="exp. excl. (SModelS)" )
    except Exception as e:
        logger.error ( "could not draw SModelS exclusion lines: %s", e )

def _cutoffTickLabel ( value : float ) -> str:
    """ the label of a tick that marks a cut-off axis, e.g. '> 2000' if 2000
    is the highest x value of the grid; integer-valued masses are rendered
    as integers, e.g. '2000.0' becomes '2000' """
    if abs ( value - round ( value ) ) < 1e-6:
        return f"> {int(round(value))}"
    return f"> {value:.4g}"

def addCutoffTicks ( ax, gridxmax : float, gridymax : float ) -> None:
    """ if we do not show the entire SModelS grid, i.e. high values are cut
    off because the axis limits end below the grid's largest value, add a
    tick at the edge of the axis that indicates how far the grid goes,
    e.g. '> 2000', if 2000 is the highest x value
    :param ax: the matplotlib axes
    :param gridxmax: the highest x value of the grid, -inf if unknown
    :param gridymax: the highest y value of the grid, -inf if unknown
    """
    for axis, gridmax in [ ( "x", gridxmax ), ( "y", gridymax ) ]:
        if gridmax == -float ( "inf" ):
            continue
        if axis == "x":
            ticks = list ( ax.get_xticks() )
            ticklabels = [ t.get_text() for t in ax.get_xticklabels() ]
            umin, umax = ax.get_xlim()
            set_ticks, set_ticklabels = ax.set_xticks, ax.set_xticklabels
        else:
            ticks = list ( ax.get_yticks() )
            ticklabels = [ t.get_text() for t in ax.get_yticklabels() ]
            umin, umax = ax.get_ylim()
            set_ticks, set_ticklabels = ax.set_yticks, ax.set_yticklabels
        if len ( ticks ) == 0 or len ( ticks ) != len ( ticklabels ):
            continue
        span = umax - umin
        if span <= 0.:
            continue
        ## the grid does not extend beyond the axis limits? nothing to do
        if gridmax <= umax + 1e-6 * span:
            continue
        label = _cutoffTickLabel ( gridmax )
        ## place the tick at the upper edge of the axis; if a tick already
        ## sits there, relabel that one instead of adding a new one
        idx = None
        for i, t in enumerate ( ticks ):
            if abs ( t - umax ) <= 1e-6 * span:
                idx = i
        if idx == None:
            ticks = ticks + [ umax ]
            ticklabels = ticklabels + [ label ]
        else:
            ticklabels = ticklabels[:idx] + [ label ] + ticklabels[idx+1:]
        set_ticks ( ticks )
        if axis == "y":
            ## the y position of y tick labels is managed by matplotlib and
            ## gets reset to the tick location at draw time, so we cannot
            ## simply move the tick label upwards. blank the tick label and
            ## draw our own text instead, left of the axis and above all
            ## other tick labels
            ticklabels = [ "" if tl == label else tl for tl in ticklabels ]
            set_ticklabels ( ticklabels )
            ax.text ( -0.04, 1.02, label, transform = ax.transAxes,
                      ha = "right", va = "bottom" )
        else:
            set_ticklabels ( ticklabels )
            ## move the cutoff label into its own row below the regular
            ## tick labels, and a bit further left
            for ticktext in ax.get_xticklabels():
                if ticktext.get_text() != label:
                    continue
                x, y = ticktext.get_position()
                ticktext.set_position ( ( x - .005 * span, y - .04 ) )
                break
        logger.info ( f"axis {axis} is cut off, the grid extends to "
                      f"{gridmax}: added tick '{label}' at {umax}" )

def createUglyPlot( validationPlot,silentMode=True, looseness = 1.2,
        options : dict = {} ):
    """
    Uses the data in validationPlot.data and the official exclusion curves
    in validationPlot.officialCurves to generate the "ugly" exclusion plot

    :param validationPlot: ValidationPlot object
    :param silentMode: If True the plot will not be shown on the screen
    :return: TCanvas object containing the plot
    """
    def get ( var, mlist ): # get variable "var" from list of dicts, mlist
        return [ d[var] for d in mlist ]
    import matplotlib.pylab as plt
    plt.dontplot = False
    plt.clf()
    plt.grid(visible=False )
    logger.info ( f"now create ugly plot for {validationPlot.expRes.globalInfo.id}, {validationPlot.txName}: {validationPlot.axes}" )
    origdata = getGridPoints ( validationPlot )
    xlabel, ylabel = 'x','y'
    xrange = getAxisRange ( options, "xaxis" )
    yrange = getAxisRange ( options, "yaxis" )
    excluded, allowed, excluded_border, allowed_border, gridpoints = [],[],[],[],[]
    cond_violated, noresult = [], []
    kfactor=None
    logY = yIsLog ( validationPlot )
    tavg = 0.
    countPts = 0 ## count good points

    if not validationPlot.data:
        logger.debug("Data for validation plot is not defined.")
        # x,y = get
        return (None,None)
        ## sys.exit()

    nErrors = 0
    nPointsOnPlane = 0
    nPointsWithoutAxes = 0
    # Get excluded and allowed points:
    nmax = len(validationPlot.data)
    if False:
        nmax = 20
    ndots = 30
    ndigits = int(math.ceil(math.log10(nmax)))
    ntext = 29
    try:
        ndots = shutil.get_terminal_size().columns - ntext-2-ndigits
    except Exception as e:
        pass
    if "COLUMNS" in os.environ:
        ndots = int(os.environ["COLUMNS"])-ntext-2-ndigits
    dn = int(math.ceil(nmax/ndots))
    print ( " "*int(ntext+ndigits+ndots-5), end="<\r" )
    print ( f"[uglyMatplotlib] checking {nmax} validation points >", end="" )
    xcontainer,ycontainer=[],[]
    is1d = False
    smodelspts, smodelsexpppts = [], []
    for ctPoints,pt in enumerate(validationPlot.data):
        if ctPoints % dn == 0:
            print ( ".", end="", flush=True )
        if ctPoints == nmax:
            print ( "[uglyMatplotlib] emergency break" )
            break
        if "error" in pt.keys():
            if "axes" in pt and pt["axes"]!=None and len(pt["axes"])>0:
                noresult.append ( pt["axes"] )
                nErrors += 1
                nPointsOnPlane += 1
                continue
            else:
                nErrors += 1
                nPointsWithoutAxes += 1
                continue
        nPointsOnPlane += 1
        if pt["UL"] == None:
            logger.debug ( f"No upper limit for {pt}" )
            continue
        ## ULs are sometimes written as strings in the validation data
        pt["UL"] = evalStr ( pt["UL"] )
        countPts += 1
        if kfactor == None and "kfactor" in pt:
            kfactor = pt ['kfactor']
        else:
            if "kfactor" in pt:
                if abs(kfactor - pt['kfactor'])> 1e-5:
                    logger.error("kfactor not a constant throughout the plane!")
                    sys.exit()

        xvals = pt['axes']
        if xvals == None or len(xvals)==0:
            # dont have any coordinates? skip.
            logger.warning ( f'do I need to skip {pt}?' )
            nErrors += 1
            nPointsWithoutAxes += 1
            continue
        if "t" in pt:
            tavg += pt["t"]
        r = pt['signal']/pt ['UL']
        if type(xvals) == dict:
            if not "x" in xvals:
                continue
        # if isinstance(xvals,dict):
            if len(xvals) == 1:
                x,y = xvals['x'],r
                ylabel = "r = #sigma_{signal}/#sigma_{UL}"
                is1d = True
            else:
                x = xvals["x"]
                if "y" in xvals:
                    y = xvals['y']
                elif "w" in xvals:
                    y = xvals['w']
        else:
            x,y = pt['axes']
        if logY:
            if type(y)==str and y=="stable":
                y = widthOfStableParticles
            if y > 1e-8:
                continue
        if not isWithinRange ( xrange, x ):
            continue
        if not isWithinRange ( yrange, y ):
            continue
        xcontainer.append ( x )
        ycontainer.append ( y )
        coords = { "x": x, "y": y }
        ## collect the good points, so we can draw the SModelS exclusion
        ## contours the same way as in the pretty plots
        if not is1d:
            smodelspts.append ( { "x": x, "y": y, "r": r } )
            if "eUL" in pt and pt["eUL"] != None and pt["eUL"] > 0.:
                smodelsexpppts.append ( { "x": x, "y": y,
                        "r": float(pt["signal"])/float(pt["eUL"]) } )

        if 'condition' in pt and pt['condition'] and pt['condition'] > 0.05:
            logger.warning( f"Condition violated at {pt['condition']} for file {pt['slhafile']}" )
            cond_violated.append( coords )
        elif r > 1.:
            if r < looseness:
                excluded_border.append( coords )
            else:
                excluded.append( coords )
        else:
            if r> 1./looseness:
                allowed_border.append( coords )
            else:
                allowed.append( coords )
    print ( )


    logger.info ( "done!" )

    massPlane = MassPlane.fromString( validationPlot.txName, validationPlot.axes )
    ## the highest x and y values of the grid, to detect cut-off axes
    gridxmax, gridymax = -float ( "inf" ), -float ( "inf" )
    for ctr,coords in enumerate(origdata):
        #masses = removeUnits ( pt[0], standardUnits=GeV )
        #coords = massPlane.getXYValues(masses)
        if coords != None and "y" in coords and coords["y"] != None:
            if logY and coords["y"]>1e-8:
                # coords["y"]=math.exp(-coords["y"]) * 10**(-3)
                coords["y"]=expAuxiliaryFuncs.unscaleWidth ( coords["y"] )
            ## record the grid extent before the range cuts are applied
            if coords["x"] != None:
                gridxmax = max ( gridxmax, coords["x"] )
            gridymax = max ( gridymax, coords["y"] )
            if xrange != None and not ( xrange[0] < coords["x"] < xrange[1] ):
                continue
            if yrange != None and not ( yrange[0] < coords["y"] < yrange[1] ):
                continue
            pt = { "i": len(gridpoints), "x": coords["x"], "y": coords["y"] }
            gridpoints.append( pt )

    if countPts == 0:
        logger.warning ( "no good points??" )
        return ( None, None )
    tavg = tavg / len (validationPlot.data )

    def plotOfficalCurve ( p : dict, xrange, yrange, color : str = "black",
           label : str = "exclusion (official)", linestyle : str = "-",
           linewidth : int = 2 ):
        """ plot one of the official curves """
        if type(p) not in [ dict ]:
            logger.error ( "exclusion lines are not dicts, are you sure you are not using sms.root files?" )
            return
        px, py = filterWithinRanges ( p["points"], xrange, yrange )
        try:
            plt.plot ( px, py, c="white", linewidth=linewidth+1, zorder=7,
                       alpha=0.7 )
        except ValueError as e:
            print ( f"[uglyMatplotlib] ValueError: {e}" )
        if "ExclusionP1" in p["name"] or "ExclusionM1" in p["name"]:
            label = ""
            linestyle = "dotted"
        try:
            plt.plot ( px, py, c=color, label=label,
                       linestyle=linestyle, zorder=8, linewidth=linewidth )
        except ValueError as e:
            print ( f"[uglyMatplotlib] ValueError: {e}" )

    for p in validationPlot.officialCurves:
        if not "name" in p or "P1" in p['name'] or "M1" in p['name']:
            continue
        plotOfficalCurve ( p, xrange, yrange, "black", "exclusion (official)", "-" )

    if options["drawExpected"]:
        for p in validationPlot.expectedOfficialCurves:
            linewidth, color, label = 2, "black", "exp. excl. (official)"
            if "P1" in p['name'] or "M1" in p['name']:
                linewidth, color, label = 1, "gray", None
            plotOfficalCurve ( p, xrange, yrange, color, label,
                   ":", linewidth )

    ax = plt.gca()
    if logY:
        ax.set_yscale('log')
    fig = plt.gcf()
    ## make room at the bottom for the smodels logo, the subtitle, and
    ## the "points w/o results" line
    fig.subplots_adjust ( bottom = 0.20 )

    base = []
    dx = .12 ## top, left
    nleg = 5
    from sympy import var
    xvar_,yvar_,zvar_,wvar_ = var( "xvar_ yvar_ zvar_ wvar_" )
    g=eval(validationPlot.axes.replace("x","xvar_").replace("y","yvar_").replace("z","zvar_").replace("w","wvar_" ) )
    if type(g) == dict:
        reverse = False
    else:
        reverse = (g[1][0]==yvar_) ## do reverse if [x,*],[y,*] type of plot (eg TGQ)
    if reverse: ## if it is an [x,*],[y,*] plot, put legend to right, not left
        dx = .53
    ## the allowed/excluded marker groups get no labels of their own -- they
    ## are collapsed into single legend entries below (green+light green,
    ## red+orange, each on one line)
    if len(allowed)>0:
        plt.plot ( get("x",allowed), get("y",allowed), marker="o", \
                   linestyle=None, c="green", linewidth=0, markersize=4, \
                   zorder = 3 )
    if len(excluded)>0:
        plt.plot ( get("x",excluded), get("y",excluded), marker="o", \
                   linestyle=None, c="red", linewidth=0, markersize=4, \
                   zorder = 4 )
    if len(allowed_border)>0:
        plt.plot ( get("x",allowed_border), get("y",allowed_border), marker="o", \
                   linestyle=None, c="limegreen", linewidth=0, markersize=4,
                   zorder = 5)
    if len(excluded_border)>0:
        plt.plot ( get("x",excluded_border), get("y",excluded_border), marker="o", \
                   linestyle=None, c="orange", linewidth=0, markersize=4, \
                   zorder = 6)
    if len(cond_violated)>0:
        plt.plot ( get("x",cond_violated), get("y",cond_violated), marker="o", \
                linestyle=None, c="gray", linewidth=0, \
                label="condition violated" )
    if len(noresult)>0 and len(xcontainer)>0:
        filterednoresult = []
        xRange = ( min(xcontainer)*.8-2, max(xcontainer)*1.1+2 )
        yRange = ( min(ycontainer)*.8-2, max(ycontainer)*1.1+2 )
        if logY:
            yRange = ( min(ycontainer)*.2, max(ycontainer)*5. )
        for r in noresult:
            if "x" in r and isWithinRange ( xRange, r["x"] ):
                if not "y" in r:
                    filterednoresult.append (  r )
                elif "y" in r and isWithinRange ( yRange, r["y"] ):
                    filterednoresult.append (  r )
        plt.plot ( get("x",filterednoresult), get("y",filterednoresult), marker="o", \
                   linestyle=None, c="gray", linewidth=0, markersize=2, label="no result", zorder = 1)
    if len(gridpoints)>0:
        zorder = 12
        if len(gridpoints)>3000: # a lot of points? put to background!
            zorder = 2
        ## draw a white cross (50% larger) beneath the blue one, so the
        ## blue crosses get a white border and stand out from the markers
        plt.plot ( get("x",gridpoints), get("y",gridpoints), marker="+", \
                   linestyle=None, c="white", linewidth=0, markersize=4.5, zorder = zorder )
        plt.plot ( get("x",gridpoints), get("y",gridpoints), marker="+", \
                   linestyle=None, c="blue", linewidth=0, markersize=3, label=f"SModelS grid: {len(gridpoints)} pts", zorder = zorder )
    ## draw the SModelS exclusion lines, the same way as in the pretty plots
    drawSModelSExclusionLines ( smodelspts, smodelsexpppts, options )
    ## zoom onto the points that have results, in a similar fashion as the
    ## pretty plots do, but show a bit more of the surroundings
    if not logY:
        allresults = allowed + excluded + allowed_border + excluded_border
        if len(allresults) > 1:
            xmin, xmax = min ( get("x",allresults) ), max ( get("x",allresults) )
            ymin, ymax = min ( get("y",allresults) ), max ( get("y",allresults) )
            ## the pretty plots autoscale with ~5% margins, show a bit more
            fx = .125 * ( xmax - xmin )
            fy = .125 * ( ymax - ymin )
            ax.set_xlim ( xmin - fx - 1., xmax + fx + 1. )
            ax.set_ylim ( ymin - fy - 1., ymax + fy + 1. )
    ## if we do not show the entire SModelS grid, i.e. the axis limits cut
    ## off high values, mark the edge with a tick labelled e.g. "> 2000"
    addCutoffTicks ( ax, gridxmax, gridymax )
    axes = prettyAxes(validationPlot)
    axes = axes.replace("*","")
    axes = axes.replace("0.5",".5")
    ## render integer-valued masses as integers, e.g. '695.0' -> '695'
    axes = intifyAxesTitle ( axes )
    axes = axes.replace("anyBSM","*")
    #axes = axes.replace("MET","$\\\\slash{E}_T}$" )
    title = validationPlot.expRes.globalInfo.id + " " \
            + validationPlot.txName # + ": " + axes
    subtitle = getDatasetDescription ( validationPlot, maxLength = 50 )
    figureUrl = getFigureUrl(validationPlot)

    if len(validationPlot.expRes.datasets) == 1 and \
            type(validationPlot.expRes.datasets[0].dataInfo.dataId)==type(None):
        subtitle = "dataset: UL"

    # sns.set()
    # plt.title(title)
    plt.text ( .04, .95, title, fontsize=12, transform = fig.transFigure )
    if logY: # y>1e-24 and y<1e-6:
        ## assume that its a "width" axis
        ymin = min ( ycontainer ) * 0.5
        ymax = max ( ycontainer ) * 2.
        #base.GetYaxis().SetRangeUser( ymin, ymax )
    else:
        if not "style" in options or not "axis" in options["style"]:
            pass
    plt.xlabel ( xlabel )
    plt.ylabel ( ylabel )
    ## the subtitle sits right of the smodels logo, which spans about
    ## a fifth of the figure width in the bottom left corner, flush with
    ## the bottom -- so keep it on the lower of the two bottom rows
    ysubtitle = .03
    plt.text(.21, ysubtitle, subtitle,fontsize=10, transform = fig.transFigure )
    #if figureUrl:
    plt.text ( .95, .95, axes, fontsize = 8, transform = fig.transFigure,
               horizontalalignment = "right" )
    if False:
        plt.text ( .05, .023, str(figureUrl), fontsize=10,
                   horizontalalignment = "right", transform=fig.transFigure )

    if kfactor != None and abs ( kfactor - 1. ) > 1e-2:
        plt.text ( .93, .18, f"k-factor {kfactor:.2f}", c="gray",
                   fontsize = 10, rotation=90, transform = fig.transFigure )
    ## bottom right, so it does not collide with the smodels logo,
    ## which sits in the bottom left corner. One row above the subtitle,
    ## so the two never overwrite each other even for long subtitles
    dxpnr = .95
    halign = "right"
    ypnr = .085
    ### we write <number of error points> / <number of points in plane> [<number of points in tarball]
    plt.text ( dxpnr, ypnr, f"{nErrors}/{nPointsOnPlane} [{len(validationPlot.data)}] points w/o results",
            c="gray", fontsize=10, transform = fig.transFigure,
            horizontalalignment=halign )
    ## assemble the legend: collapse the (allowed, allowed-but-close) and the
    ## (excluded, excluded-but-close) marker pairs into single entries that
    ## show both markers on one line, e.g. "o o  allowed (but close)"
    from matplotlib.legend_handler import HandlerTuple
    from matplotlib.lines import Line2D
    def proxy ( c, marker="o", markersize=4 ):
        return Line2D ( [], [], marker=marker, linestyle=None, c=c,
                        linewidth=0, markersize=markersize )
    def lineproxy ( c, linestyle, linewidth=2 ):
        return Line2D ( [], [], linestyle=linestyle, c=c, linewidth=linewidth )
    leg_handles, leg_labels = [], []
    def addLeg ( h, l ):
        leg_handles.append ( h )
        leg_labels.append ( l )
    ## the auto-generated entries (official curves, SModelS lines, ...)
    automap = {}
    for h,l in zip ( *ax.get_legend_handles_labels() ):
        if l not in automap:
            automap[l] = h
    def takeAuto ( label ):
        if label in automap:
            addLeg ( automap[label], label )
    ## official exclusion: observed (solid) and expected (dotted) on one line
    if "exclusion (official)" in automap and "exp. excl. (official)" in automap:
        addLeg ( ( lineproxy("black","-"), lineproxy("black",":") ),
                 "exclusion (official)" )
        automap.pop ( "exclusion (official)" )
        automap.pop ( "exp. excl. (official)" )
    else:
        takeAuto ( "exclusion (official)" )
        takeAuto ( "exp. excl. (official)" )
    ## allowed: the green and light green points on one line, the light
    ## green one (the "but close" variant) wrapped in parentheses
    if len(allowed)>0 and len(allowed_border)>0:
        addLeg ( BracketedTuple ( [ proxy("green"), proxy("limegreen") ] ),
                 "allowed (but close)" )
    elif len(allowed)>0:
        addLeg ( proxy("green"), "allowed" )
    elif len(allowed_border)>0:
        addLeg ( proxy("limegreen"), "allowed (but close)" )
    ## excluded: the red and orange points on one line, the orange one
    ## (the "but close" variant) wrapped in parentheses
    if len(excluded)>0 and len(excluded_border)>0:
        addLeg ( BracketedTuple ( [ proxy("red"), proxy("orange") ] ),
                 "excluded (but close)" )
    elif len(excluded)>0:
        addLeg ( proxy("red"), "excluded" )
    elif len(excluded_border)>0:
        addLeg ( proxy("orange"), "excluded (but close)" )
    takeAuto ( "condition violated" )
    takeAuto ( "no result" )
    takeAuto ( f"SModelS grid: {len(gridpoints)} pts" )
    ## SModelS exclusion: observed (solid) and expected (dotted) on one line
    if "exclusion (SModelS)" in automap and "exp. excl. (SModelS)" in automap:
        addLeg ( ( lineproxy("blue","-",2), lineproxy("blue",":",1) ),
                 "exclusion (SModelS)" )
        automap.pop ( "exclusion (SModelS)" )
        automap.pop ( "exp. excl. (SModelS)" )
    else:
        takeAuto ( "exclusion (SModelS)" )
        takeAuto ( "exp. excl. (SModelS)" )
    ## anything else that carries a label
    for l,h in automap.items():
        if l not in leg_labels:
            addLeg ( h, l )
    ## a note as the last line of the legend: the solid lines are the
    ## observed exclusions, the dotted ones the expected ones
    addLeg ( Line2D ( [], [], linestyle=None, linewidth=0, marker="" ),
             "dotted lines: expectations" )
    l = plt.legend ( leg_handles, leg_labels,
                     handler_map={ tuple: HandlerTuple(ndivide=None),
                                   BracketedTuple: HandlerBracketedTuple() },
                     loc="best" )
    l.set_zorder(20)
    ## left-align the note line ("dotted lines: expectations") with the
    ## markers: it has an empty handle, so shrink the handle box of that
    ## legend row to zero width ...
    from matplotlib.offsetbox import DrawingArea
    notelabel = leg_labels[-1]
    for box in iterBoxes ( l._legend_box ):
        kids = getattr ( box, "get_children", lambda: [] )()
        areas = [ k for k in kids if isinstance ( k, DrawingArea ) ]
        if not areas:
            continue
        ## all texts in this row (they sit inside TextAreas)
        rowtext = "".join ( t.get_text() for t in iterBoxes ( box )
                if isinstance ( t, mtext.Text ) )
        if notelabel in rowtext:
            for k in areas:
                k.set_width ( 0 )
            ## ... and move the note text itself further left, past the
            ## handle->text spacing, flush with the legend's left edge
            for t in iterBoxes ( box ):
                if isinstance ( t, mtext.Text ) and t.get_text() == notelabel:
                    x, y = t.get_position()
                    t.set_position ( ( x - l.handletextpad * t.get_fontsize(),
                                       y ) )
    if options["extraInfo"]: ## a timestamp, on the right border
        import time
        plt.text ( .93, .65, time.strftime("%b %d, %Y, %H:%M"), c="gray",
                   fontsize = 9, transform=fig.transFigure,
                   rotation = 90 )
    if options["preliminary"] not in [ False, "False" ]:
        ## preliminary label, ugly plot
        plt.text ( .3, .4, "SModelS preliminary", c="blue",
                   fontsize = 18, transform=fig.transFigure,
                   rotation = -25, zorder=100 )

    if not silentMode:
        _ = raw_input("Hit any key to close\n")

    return plt,base
