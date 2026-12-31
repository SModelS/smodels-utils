#!/usr/bin/env python3

"""
.. module:: runValidation.py
   :synopsis: runs the validation procedure, defined in an ini file.

"""

__all__ = [ "validatePlot" ]

import argparse
import ast
import copy
import json
import logging
import os
import shlex
import sys
import time
from typing import Optional, Tuple, Union

from sympy import var

def filterSLHAStuff() -> None:
    """ suppress the (expected) invalid decay warnings from SModelS """
    import logging
    class SuppressInvalidDecayWarning(logging.Filter):
        def filter(self, record) -> bool:
            return not (
                record.levelno == logging.WARNING
                and ( "No valid decay found for" in record.getMessage()
                or " has a total width/mass =" in record.getMessage() )
            )

    from smodels.base.smodelsLogging import logger
    logger.addFilter ( SuppressInvalidDecayWarning() )

filterSLHAStuff()

# these are needed at module level, so that this module can also be
# imported (e.g. "from runValidation import validatePlot"), and not
# only run as a script. When run as a script, the imports in the
# __main__ block below are then simply no-ops.
from smodels.base.smodelsLogging import logger
from smodels.base.physicsUnits import TeV
from validationHelpers import getAxisType, compareTwoAxes, axisV2ToV3, \
        intifyAxesTitle, prettyAxes
from smodels_utils.helper.terminalcolors import *

try:
    from ConfigParser import SafeConfigParser, NoOptionError
except ImportError:
    from configparser import ConfigParser, NoOptionError


def starting( expRes, txnameStr : str, axes, pretty ) -> None:
    """ announce that we start validating one txname/axes combination """
    from validationHelpers import prettyAxesV3, getAxisType
    atype = getAxisType ( axes )
    saxes = str(axes).replace(" ","")
    if atype == "v3":
        saxes = prettyAxesV3 ( axes )
    spretty = "ugly"
    if pretty:
        spretty = "pretty"
    expid = expRes.globalInfo.id
    print( f"{GREEN}starting {expid}:{txnameStr}:{saxes} ({spretty}){RESET}" )
    # logger.info( f"{GREEN}{expRes.globalInfo.id}:{txnameStr}:{saxes}{RESET}" )

def _valPlotKwargs ( options : dict, kfactor : float, namedTarball,
        keep : bool, combine : bool ) -> dict:
    """ assemble the keyword arguments shared by all ValidationPlot
    constructors.

    :param options: validation options
    :param kfactor: global k-factor for the theory predictions
    :param namedTarball: tarball explicitly specified in the database
    :param keep: keep temporary directories
    :param combine: combine signal regions instead of using the best one
    :return: dictionary of keyword arguments
    """
    return dict ( slhadir = None, options = options, kfactor = kfactor,
                  namedTarball = namedTarball, keep = keep, combine = combine )

def getValPlotObj ( expRes, txnameStr : str, axes, db, slhadir, options : dict,
        kfactor, namedTarball, keep : bool, combine : bool ) -> object:
    """
    Instantiate the correct ValidationPlot class (v2 or v3 axes).

    :param expRes: a ExpResult object containing the result to be validated
    :param txnameStr: String describing the txname (e.g. T2tt)
    :param axes: the axes string describing the plane to be validated
                 (e.g.  2*[[x,y]] or {0:'x',1:'y',2:'1',3:'x',4:'y',5:'1'})
    :param slhadir: folder containing the SLHA files corresponding to txname
    or the .tar.gz file containing the SLHA files.
    :param db: the database object
    :param kfactor: optional global k-factor value to re-scale
                    all theory prediction values
    :param combine: combine signal regions, or use best signal region
    :param namedTarball: if not None, then this is the name of the tarball explicitly specified in Txname.txt
    :param keep: keep temporary directories
    :return: ValidationPlot object
    """
    axisType = getAxisType ( axes )
    kwargs = _valPlotKwargs ( options, kfactor, namedTarball, keep, combine )
    if axisType == "v3":
        valPlot = graphsValidationObjs.ValidationPlot ( expRes, txnameStr, axes,
                db, **kwargs )
    else:
        valPlot = validationObjs.ValidationPlot ( expRes, txnameStr, axes, db,
                **kwargs )
    return valPlot

def validatePlot( expRes, txnameStr : str, axes, slhadir, options : dict,
        db, kfactor : float = 1., pretty : Union[bool, str] = False,
        combine : bool = False, namedTarball = None,
        keep : bool = False ) -> Union[object, bool]:
    """
    Creates a validation plot and saves its output.

    :param expRes: a ExpResult object containing the result to be validated
    :param txnameStr: String describing the txname (e.g. T2tt)
    :param axes: the axes string describing the plane to be validated
                 (e.g.  2*[[x,y]] or {0:'x',1:'y',2:'1',3:'x',4:'y',5:'1'})
    :param slhadir: folder containing the SLHA files corresponding to txname
    or the .tar.gz file containing the SLHA files.
    :param db: the database object
    :param kfactor: optional global k-factor value to re-scale
                    all theory prediction values
    :param pretty: If True it will generate "pretty" plots, if "both", will
    :param combine: combine signal regions, or use best signal region
    :param namedTarball: if not None, then this is the name of the tarball explicitly specified in Txname.txt
    :param keep: keep temporary directories
    :return: ValidationPlot object or False
    """
    starting( expRes, txnameStr, axes, pretty )
    if options["useFullJsonLikelihoods"]==True:
        if hasattr ( expRes.globalInfo, "statModels" ):
            for srNameSet,model_types in expRes.globalInfo.statModels.items():
                ## enable the last one
                expRes.globalInfo.statModels[srNameSet]= [ model_types[-1] ]
            logger.info ( f"{YELLOW} full pyhf likelihood mode enabled{RESET}" )

    valPlot = getValPlotObj ( expRes, txnameStr, axes = axes, db = db,
                slhadir = None, options = options, kfactor=kfactor,
                namedTarball = namedTarball, keep = keep, combine = combine )

    if valPlot.niceAxes == None:
        logger.info ( "valPlot.niceAxes is None. Skip this." )
        return False
    if options["generateData"] != False:
        valPlot.setSLHAdir(slhadir)
        valPlot.getDataFromPlanes()
    else:
        valPlot.loadData()
    if not valPlot.data:
        if options["generateData"] is None:
            logger.info ( "data generation on demand was specified (generateData=None) and no data found. Lets generate!" )
            valPlot.getDataFromPlanes()
            # we did generate data
            options["generateData"]=True
    if pretty in [ True ]:
        valPlot.getPrettyPlot()
    if pretty in [ True, "dictonly" ]:
        if options["generateData"]!=False:
            # if ondemand we save also, new points might have been added
            valPlot.saveData()
        if pretty not in [ "dictonly" ]:
            valPlot.savePlot( fformat = "png" )
        if options["pdfPlots"] and pretty not in [ "dictonly" ]:
            valPlot.toPdf()

    if pretty in [ False ]:
        valPlot.getUglyPlot()
        if options["generateData"]:
            valPlot.saveData()
        valPlot.savePlot( fformat = "png" )
        if options["pdfPlots"]:
            valPlot.toPdf()
        if valPlot.isOneDimensional() and options.get ( "printReproduceCommand", True ):
            print ( f"[runValidation] reproduce this plot with:\n"
                    f"{reproduceOneDCommand ( valPlot, options )}" )
    return valPlot

def createRedBlackPlot ( expRes, txnameStr : str, axes, db,
            slhadir, options : dict, kfactor, namedTarball, keep : bool,
            combine : bool ) -> None:
    """ create the red-black plots """
    valPlot = getValPlotObj ( expRes, txnameStr, axes = axes , db=db,
            slhadir = None, options = options, kfactor=kfactor,
            namedTarball = namedTarball, keep = keep, combine = combine )
    ## the [reference] section of the ini file defines the reference result
    ## the red-black paper plot is based on: which analysis to compare
    ## against (referenceId), and where its validation data lives
    refOpts = referenceOptions ( )
    pp_specific_options = { "enable": True, "drawbestsr": False, "drawobsofficialpm1": False,
            "drawexpofficialpm1": True, "drawobspm1": False,
            "title_fontsize": 12, "sort_segments": True,
            "sort_within_segments": False, "guess_blueband": True,
            "max_y": "auto", "min_y": "auto", "min_x": "auto", "max_x": "auto",
            "style": "default", "remove_segments": None,
            "referenceId": refOpts["referenceId"], # which analysis to compare against ([reference] section)
            "referenceValidationFolder": refOpts["referenceValidationFolder"], # folder of its validation data
            "show_points": False, "pdf_also": False }
    #pp_specific_options["logy" ] = True
    #pp_specific_options["logymin" ] = .3
    if parser.has_section("drawPaperPlot"):
        updateOptions ( pp_specific_options, parser, "drawPaperPlot" )
    drawPaperPlot ( valPlot, _cleanOptionsForPaperPlot ( options ),
                    pp_specific_options )

def _reproduceArg ( value ) -> str:
    """ format one option value for the reproduce command """
    if isinstance ( value, bool ):
        return "true" if value else "false"
    if value is None:
        return "none"
    return shlex.quote ( str ( value ) )

def _axesArg ( axes ) -> str:
    """ render the axes argument for the reproduce command.

    Dict axes are printed with double-quoted strings, so shlex.quote can wrap
    the whole argument in single quotes without escaping every quote. Axes are
    usually passed around as strings, so parse those first when they hold a
    dict literal.
    """
    if isinstance ( axes, str ):
        try:
            axes = ast.literal_eval ( axes )
        except ( SyntaxError, ValueError ):
            return axes
    if not isinstance ( axes, dict ):
        return str ( axes )
    def fmt ( value ):
        return json.dumps ( value ) if isinstance ( value, str ) else str ( value )
    return "{" + ", ".join ( f"{fmt(k)}: {fmt(v)}"
            for k, v in axes.items() ) + "}"

def _appendOptionArgs ( parts : list, options : dict, defaults : dict,
        prefix : str, skip : set = frozenset() ) -> None:
    """ append all options that differ from their default to the command
    line 'parts', in sorted order. """
    for key in sorted ( options ):
        if key in skip or key not in defaults:
            continue
        value = options[key]
        if value == defaults[key]:
            continue
        parts += [ f"--{prefix}-{key}", _reproduceArg ( value ) ]

def _cleanOptionsForPaperPlot ( options : dict ) -> dict:
    """ keep only the general options that drawPaperPlot.py evaluates;
    all other options (data generation, validation infrastructure, ...)
    are irrelevant for the paper plot and are dropped, both for the
    reproduce command and for the option dict handed over in-process """
    from drawPaperPlot import usedGeneralOptions
    return { key: options[key] for key in usedGeneralOptions
             if key in options }

def reproduceCommand ( valPlot, general_options : dict,
        specific_options : dict ) -> str:
    """ return the drawPaperPlot.py command that reproduces this plot """
    from drawPaperPlot import defaultGeneralOptions, defaultSpecificOptions
    generalDefaults = defaultGeneralOptions()
    specificDefaults = defaultSpecificOptions()
    # the script is always run from the validation directory
    script = "./drawPaperPlot.py"
    # parts = [ "python3", shlex.quote ( script ),
    parts = [ shlex.quote ( script ),
              shlex.quote ( str ( valPlot.expRes.globalInfo.id ) ),
              shlex.quote ( str ( valPlot.txName ) ),
              shlex.quote ( _axesArg ( valPlot.axes ) ) ]
    databasePath = getattr ( valPlot, "databasePath", None )
    if not databasePath:
        databasePath = general_options.get ( "databasepath" )
    if databasePath:
        databasePath = os.path.expanduser ( str ( databasePath ) )
        parts += [ "-d", shlex.quote ( os.path.abspath ( databasePath ) ) ]
    parts += [ "--dataselector", "combined" ]
    kfactor = getattr ( valPlot, "kfactor", 1. )
    if kfactor not in [ None, 1, 1.0 ]:
        parts += [ "-k", str ( kfactor ) ]
    if getattr ( valPlot, "keep", False ):
        parts.append ( "--keep" )
    if general_options.get ( "show", False ):
        parts.append ( "--show" )
    # axis and databasepath are passed as positional/-d arguments,
    # show is passed via the dedicated --show flag above
    skipGeneral = { "axis", "databasepath", "show" }
    _appendOptionArgs ( parts, _cleanOptionsForPaperPlot ( general_options ),
                        generalDefaults, "general", skipGeneral )
    _appendOptionArgs ( parts, specific_options, specificDefaults, "specific" )
    return " ".join ( parts )


def reproduceOneDCommand ( valPlot, options : dict ) -> str:
    """ return the oneDPlot.py command that reproduces this 1d plot """
    script = "./oneDPlot.py"
    parts = [ shlex.quote ( script ),
              "-a", shlex.quote ( str ( valPlot.expRes.globalInfo.id ) ),
              "-t", shlex.quote ( str ( valPlot.txName ) ) ]
    axes = _axesArg ( valPlot.axes )
    if axes:
        parts += [ "-A", shlex.quote ( axes ) ]
    databasePath = getattr ( valPlot, "databasePath", None )
    if not databasePath:
        databasePath = options.get ( "databasepath" )
    if databasePath:
        databasePath = os.path.expanduser ( str ( databasePath ) )
        parts += [ "-d", shlex.quote ( os.path.abspath ( databasePath ) ) ]
    validationFolder = options.get ( "validationFolder", "validation" )
    if validationFolder and validationFolder != "validation":
        parts += [ "--validationFolder", shlex.quote ( str ( validationFolder ) ) ]
    if options.get ( "plotInverse", False ):
        parts.append ( "--plotInverse" )
    if options.get ( "limitsOnXSecs", False ):
        parts.append ( "--limitsOnXSecs" )
    style = options.get ( "style", "" )
    if style:
        parts += [ "--style", shlex.quote ( str ( style ) ) ]
    if options.get ( "addLogo", False ):
        parts.append ( "--logo" )
    if options.get ( "show", False ):
        parts.append ( "--show" )
    return " ".join ( parts )

def drawPaperPlot ( valPlot, general_options : dict,
       specific_options : dict ) -> bool:
    """ create the red-and-black paper plot, if requested and applicable """
    if not specific_options.get ( "enable", True ):
        return False
    axis = valPlot.niceAxes
    if not "y" in axis:
        ## for now skip the 1d versions
        print ( "[runValidation] axis is 1d, skipping drawPaperPlot" )
        return False
    if not hasattr ( valPlot, "combine" ) or valPlot.combine == False:
        print ( "[runValidation] this is not an sr-combine plot: skipping production of red-black paper plot." )
        return False

    print ( f"[runValidation] reproduce this plot with:\n"
            f"{reproduceCommand ( valPlot, general_options, specific_options )}" )

    from drawPaperPlot import PaperPlot
    plot = PaperPlot( valPlot, general_options, specific_options )
    if "off" in valPlot.txName:
        ## add onshell exclusion curves
        onshellTxName = valPlot.txName.replace("off","")
        obs = valPlot.getOfficialCurves ( True, False, onshellTxName )
        doTransformCoords = False
        if len(obs) == 0 and "x - y" in valPlot.axes:
            axes = valPlot.axes.replace("x - y","y")
            obs = valPlot.getOfficialCurves ( True, False, onshellTxName,
                   axes )
            doTransformCoords = True
        valPlot.addToOfficialCurves ( obs, doTransformCoords )
        exp = valPlot.getOfficialCurves ( True, True, onshellTxName )
        if len(exp) == 0 and "x - y" in valPlot.axes:
            axes = valPlot.axes.replace("x - y","y")
            exp = valPlot.getOfficialCurves ( True, True, onshellTxName,
                   axes )
        valPlot.addToOfficialCurves ( exp, doTransformCoords )

    try:
        of = plot.draw()
    except RuntimeError as e:
        print ( f"[runValidation] RunTimeError when plotting red-and-back plot: {e}" )
        return False
    if general_options.get ( "show", False ) and of is not None:
        from validationHelpers import showPlot
        for f in of:
            showPlot ( f )
    return True

def _splitNamedTarball ( entry : str ) -> Tuple[str, str]:
    """ split a named-tarball database entry of the form
    'axis:Tarball.tar.gz' into (axis expression string, tarball file name).

    The tarball file name always starts with a capital 'T' (the txname),
    which is why the entry is split on 'T'.
    """
    tokens = entry.split ( "T" )
    axis = tokens[0][:-1]  # strip the trailing ':'
    tarball = "T" + "T".join ( tokens[1:] )
    return axis, tarball

def _axisFileStem ( axis : str ) -> str:
    """ turn an axis description into a string that is safe to use
    inside a file name """
    return axis.replace ( ",", "" ).replace ( "(", "" ).replace ( ")", "" ).\
            replace ( "/", "d" ).replace ( "*", "" )

def _sanitizeAxisName ( axis : str ) -> str:
    """ turn an axis description into a compact file-name friendly string,
    trimming integer-valued floats, e.g. '695.0' becomes '695' """
    return intifyAxesTitle ( str ( axis ) )

def _analysisFromDatafile ( dbpath : str, datafile : str ) -> str:
    """ extract the analysis name from the path of a validation data file """
    ana = datafile.replace ( dbpath, "" )
    p1 = ana.find ( "validation" )
    if p1 > 0:
        ana = ana[:p1-1]
    p2 = ana.rfind ( "/" )
    return ana[p2+1:]

def _shortenHomePath ( path : str ) -> str:
    """ replace the user's home directory (including the scratch mount
    points) by '~' in path.

    :param path: path to shorten
    :return: shortened path
    """
    home = os.environ.get ( "HOME" )
    if not home:
        return path
    for prefix in [ f"/scratch-cbe{home}", f"/scratch{home}", home ]:
        path = path.replace ( prefix, "~" )
    return path

def _resolveTarballPath ( slhadir : str, rundir : str, fname : str ) -> str:
    """ return the path of a tarball, preferring the run-specific folder.

    :param slhadir: folder containing the tarballs
    :param rundir: run-specific subfolder, e.g. '13TeV'
    :param fname: tarball file name
    :return: existing path if found, otherwise the fallback path
    """
    path = os.path.join ( slhadir, rundir, fname )
    if not os.path.isfile ( path ):
        path = os.path.join ( slhadir, fname )
    return path

def addRange ( axisName : str, opts : dict, xrange, axis : str ) -> dict:
    """ add a range condition to options, overwrite one if already there
    :param axisName: variable, "x" or "y"
    :param opts: options dictionary to update
    :param xrange: the *range parameter, eg ['[[x,y],[x,y]]:[200,500]',
    '[[x,0.0],[x,0.0]]:[220,520]'], or '[200,500]'
    :param axis: the axis expression the range should be applied to
    :return: the updated options dictionary
    """
    # the symbols needed by eval() when parsing the axis expressions
    x, y, z, w = var ( "x y z w" )
    ax = eval ( axis )
    if isinstance ( xrange, list ):
        hasFound = False
        for xr in xrange:
            tokens = xr.split ( ":" )
            if eval ( tokens[0] ) == ax:
                xrange = tokens[1]
                logger.info ( f"using {xrange} for {axisName}range" )
                hasFound = True
                break
        if not hasFound:  # we did not find this axis
            logger.warning ( f"we did not find axis range for {axis} in {xrange} in database entry {axisName}range" )
            return opts
    else:
        tokens = xrange.split ( ":" )
        if eval ( tokens[0] ) == ax:
            xrange = tokens[1]
            logger.info ( f"using {xrange} for {axisName}range" )
    if "style" in opts:
        # if the xy-axis is already in, we dont overwrite
        if not f"{axisName}axis" in opts["style"]:
            styles = opts["style"].split ( ";" )
            newstyles = [ f"{axisName}axis{xrange}" ]
            for style in styles:
                style = style.strip()
                if not f"{axisName}axis" in style and style != "":
                    newstyles.append ( style )
            opts["style"] = ";".join ( newstyles )
    else:
        opts["style"] = f"{axisName}axis{xrange}"
    return opts

def _localOptionsWithRanges ( options : dict, txname, ax : str ) -> dict:
    """ return a deep copy of 'options' with the x/y ranges of the txname
    applied for the given axis expression """
    localopts = copy.deepcopy ( options )
    if hasattr ( txname, "xrange" ):
        localopts = addRange ( "x", localopts, txname.xrange, ax )
    if hasattr ( txname, "yrange" ):
        localopts = addRange ( "y", localopts, txname.yrange, ax )
    return localopts

def find_nth ( haystack : str, needle : str, n : int ) -> int:
    """ find the n-th needle in haystack """
    start = haystack.find ( needle )
    while start >= 0 and n > 1:
        start = haystack.find ( needle, start+len(needle) )
        n -= 1
    return start

def _ratioPlotCommand ( sdbpath : str, ana1 : str, valfile1 : str,
        ana2 : str, valfile2 : str, options : dict,
        extra : str = "" ) -> str:
    """ assemble a plotRatio.py command line from its components """
    cmd = f"./plotRatio.py -m -d {sdbpath} -a1 {ana1} -v1 {valfile1} -a2 {ana2} -v2 {valfile2}{extra}"
    if "folder1" in options and options["folder1"] != "validation":
        cmd += f" -f1 {options['folder1']}"
    if "folder2" in options and options["folder2"] != "validation":
        cmd += f" -f2 {options['folder2']}"
    if "comment" in options:
        cmd += f" --comment '{options['comment']}'"
    if options.get ( "addLogo", False ):
        cmd += " --addLogo"
    return cmd

def _bestSRPlotCommand ( dbpath : str, ana : str, valfile : str,
        output : str, rank : int, nmax : int, validationPlot,
        logo : bool = False, validationfolder : str = "validation" ) -> str:
    """ assemble a plotBestSRs.py command line, that reproduces the
    bestSR plot pixel by pixel
    :param dbpath: path to the database
    :param ana: analysis name
    :param valfile: validation file name
    :param output: the output file name
    :param rank: the rank of the SR to draw
    :param nmax: maximum number of SRs to draw
    :param validationPlot: the validation plot, its axes description is
     handed over via --axesLabel, so that the CLI-drawn plot is
     pixel-equivalent to the one runValidation produces
    :param logo: if true, hand over -l, so that the CLI-drawn plot also
     carries the SModelS logo
    :param validationfolder: name of the folder in the analysis directory
     that stores the validation files
    :returns: the command line, as a string
    """
    cmd = f"./plotBestSRs.py -d {dbpath} -a {ana} -v {valfile} -o {shlex.quote ( output )} -r {rank} -n {nmax}"
    if validationPlot != None:
        cmd += f" --axesLabel {shlex.quote ( prettyAxes ( validationPlot ) )}"
    if logo:
        cmd += " -l"
    if validationfolder and validationfolder != "validation":
        cmd += f" --validationfolder {shlex.quote ( validationfolder )}"
    return cmd

def referenceOptions ( ) -> dict:
    """ the [reference] section of the ini file defines the reference
        result that the ratio plots (checkForRatioPlots) and the red-black
        paper plots (drawPaperPlot) are based on: which analysis to compare
        against (referenceId, "auto" means autodetect the -orig variant),
        and in which folder of that analysis the validation data lives
        (referenceValidationFolder) """
    ret = { "referenceId": "auto", "referenceValidationFolder": "validation" }
    if parser.has_section("reference"):
        updateOptions ( ret, parser, "reference" )
    return ret

def checkForRatioPlots ( expRes, txname : str, ax, db, combine : bool,
        opts : dict, datafile : str, axis ) -> bool:
    """ check if we should plot a ratio plot. plot, if we should
    :param txname: the txname
    :param combine: is it a combined result that is asked for?
    :param db: the database
    :param datafile: validation file
    :returns: True, if ratioplots were created, else False
    """
    ## the [ratioPlot] section of the ini file gets passed on to
    ## plotRatio.py, in analogy to how the [drawPaperPlot] section gets
    ## passed on to drawPaperPlot.py. The <enable> entry switches the
    ## ratio plots on or off. The analysis we compare against is given
    ## by the [reference] section, see below.
    ratioPlotOptions = { "enable": True }
    if parser.has_section("ratioPlot"):
        updateOptions ( ratioPlotOptions, parser, "ratioPlot" )
    if not ratioPlotOptions["enable"]:
        return False
    refOpts = referenceOptions ( )
    axis = _axisFileStem ( axis )
    if not combine: # if it isnt a combination, we dont want a ratio plot
        return False
    anaId = expRes.globalInfo.id
    dashes = anaId.count ( "-" )
    if dashes > 3:
        pos = find_nth ( anaId, "-", 4 )
        anaId = anaId[:pos]
    ## dont mess with the original selection, so make a copy
    mdb = copy.deepcopy ( db )
    ulres = mdb.getExpResults ( [ anaId ], [ None ], [ txname ],
                       dataTypes = [ "upperLimit" ] )
    del mdb
    if len(ulres)==0:
        return False # we actually do not have an UL result for that
    dbpath = db.subs[0].base
    ana1 = _analysisFromDatafile ( dbpath, datafile )
    valfile1 = os.path.basename ( datafile )
    ana2 = anaId # expRes.globalInfo.id
    saxes = _sanitizeAxisName ( axis )
    output = f"{os.path.dirname(datafile)}/ratios_{txname}_{saxes}.png"
    options = { "show": opts["show"], "output": output,
                "folder2": "validation",
                "expectationType": opts.get ( "expectationType", "aposteriori" ),
                "addLogo": opts.get ( "addLogo", False ) }
    ## hand the [ratioPlot] entries over to plotRatio.py
    options.update ( ratioPlotOptions )
    referenceId = refOpts["referenceId"]
    if referenceId not in [ None, "", "auto" ]:
        ## the reference analysis is given explicitly in the [reference]
        ## section of the ini file, e.g. referenceId = CMS-SUS-18-004:
        ## compare against the upper limit results in that folder, not the
        ## efficiency map results in the <anaId>-orig folder. this
        ## overrides the autodetection below.
        ana2 = referenceId
        valfile2 = valfile1.replace ( "_combined", "" )
    else:
        ana2origtest = f"{os.path.dirname(datafile)}../../../{ana2}-orig"
        ana2origtest = os.path.abspath ( ana2origtest )
        if os.path.exists ( ana2origtest ) and not "-orig" in ana1:
            ## if an -orig result exists with the same analysis id,
            ## compare against that one!
            ana2 = f"{ana2}-orig"
            valfile2 = valfile1
            options["label1"]="NN"
            options["label2"]="original"
        else:
            ana2 = ana2.replace("-orig","")
            valfile2 = valfile1.replace("_combined","")
    #options["zmin"]=0.
    #options["zmax"]=2.
    import plotRatio
    if not "folder1" in options:
        if "validationFolder" in opts:
            options["folder1"] = opts["validationFolder"]
            # options["folder2"] = opts["validationFolder"]
        else:
            folder1 = os.path.dirname ( datafile ).replace( dbpath, "" )
            p1 = folder1.rfind ( "/" )
            if p1 > 0:
                folder1 = folder1[p1+1:]
            options["folder1"]="validation"
    ## folder2 is the folder of the reference analysis in which its
    ## validation data lives, given by the [reference] section
    options["folder2"] = refOpts["referenceValidationFolder"]
    options["comment"]=opts["ratio_comment"]
    sdbpath = _shortenHomePath ( dbpath )
    cmd = _ratioPlotCommand ( sdbpath, ana1, valfile1, ana2, valfile2, options )
    cmd += f" --output 'ratios_{txname}_{axis}.png'"
    options["dbpath"]=dbpath
    options["analysis1"]=ana1
    options["analysis2"]=ana2
    options["valfile1"]=valfile1
    options["valfile2"]=valfile2
    options["meta"]=True
    options["drawredlines"]=False ## draw these red exclusion lines for anaid2
    print ( f"[runValidation] {cmd}" )
    plotRatio.draw ( options )

    ## now the expected case
    cmd = _ratioPlotCommand ( sdbpath, ana1, valfile1, ana2, valfile2, options,
            " -e1 -e2" )
    options["eul"] = True
    options["eul2"] = True
    output = f"{os.path.dirname(datafile)}/expected_ratios_{txname}_{axis}.png"
    cmd += f" --output 'expected_ratios_{txname}_{axis}.png'"
    options["output"] = output
    print ( f"[runValidation] {cmd}" )
    plotRatio.draw ( options )

    pathToValDir = _shortenHomePath (
            os.path.dirname ( os.path.realpath ( __file__ ) ) )
    ratioscriptfile = f"{os.path.dirname(datafile)}/ratios_{txname}_{axis}.sh"
    if not os.path.exists ( ratioscriptfile ) or os.stat ( ratioscriptfile ).st_size < 10:
        cmd = _ratioPlotCommand ( sdbpath, ana1, valfile1, ana2, valfile2, options )
        print ( f"[runValidation] now producing {ratioscriptfile}" )
        with open ( ratioscriptfile, "wt" ) as f:
            f.write ( "#!/bin/sh\n" )
            f.write ( f"# this script was automatically generated at {time.asctime()}\n" )
            f.write ( "# by runValidation.py. adapt at will, adaptations will not be overwritten.\n" )
            f.write ( "\n" )
            scmd = cmd.replace( "./plotRatio.py", f"{pathToValDir}/plotRatio.py" )
            f.write ( f"{scmd}\n\n" )
            scmd += " --eul --eul2" # --output 'expected_ratios_{txname}_{axis}.png'"
            scmd = scmd.replace ( "output 'ratios_", "output 'expected_ratios_" )
            f.write ( f"{scmd}\n\n" )
            os.chmod ( ratioscriptfile, 0o755 )
    else:
        print ( f"[runValidation] {YELLOW}NOT overwriting existing {ratioscriptfile}{RESET}" )

    return True

def checkForBestSRPlots ( expRes, txname : str, ax, db, combine : bool,
        opts : dict, datafile : str, validationPlot ) -> bool:
    """ check if we should plot a best signal region plot
    :param expRes: the experimental result
    :param txname: the txname
    :param combine: is a a combined result that is asked for?
    :param db: the database
    :param datafile: validation file
    :returns: True, if ratioplots were created, else False
    """
    axis = _axisFileStem ( validationPlot.niceAxes )
    if opts["bestSRPlots"] == False:
        return False
    if combine: # for combined plots, we dont do best SR plots
        return False
    if len ( expRes.datasets ) == 1:
        return False ## obviously not needed, whether it is effmap or UL
    if not "y" in axis: # dont make these plots for 1d cases
        return False
    dbpath = db.subs[0].base
    ana = _analysisFromDatafile ( dbpath, datafile )
    valfile = os.path.basename ( datafile )
    # print ( f"dbpath {dbpath}, ana {ana}, valfile {valfile}" )
    rank = 1
    nmax = 6
    saxes = _sanitizeAxisName ( axis )
    output = f"{os.path.dirname(datafile)}/bestSR_{txname}_{saxes}.png"
    logger.info ( f"saving bestSR plot to {YELLOW}{output}{RESET}" )
    logo = opts.get ( "addLogo", False )
    validationfolder = opts.get ( "validationFolder", "validation" )
    sdbpath = _shortenHomePath ( dbpath )
    cmd = _bestSRPlotCommand ( sdbpath, ana, valfile, output, rank, nmax,
            validationPlot, logo = logo,
            validationfolder = validationfolder )
    print ( f"[runValidation] {cmd}" )
    from plotBestSRs import plot
    plot( { "dbpath": dbpath, "analysis": ana, "validationfiles": valfile,
            "outputfile": output, "rank": rank, "nmax": nmax,
            "show": opts["show"], "validationPlot": validationPlot,
            "logo": logo, "validationfolder": validationfolder } )
    return True

def copyParfileToValidationDir ( parfile : Optional[str], expRes,
        options : dict ) -> Optional[str]:
    """ copy the parameter file to the analysis' validation folder,
        using the canonical filename 'validation.ini'
    :param parfile: path to the parameter (.ini) file
    :param expRes: the ExpResult whose validation folder is used
    :param options: options dict, used to determine the validation folder
    :return: path of the copied file, or None if it was not copied
    """
    if not parfile:
        return None
    if not os.path.isfile ( parfile ):
        logger.warning ( f"parameter file {parfile} not found, will not copy it to the validation folder" )
        return None
    validationFolder = "validation"
    if "validationFolder" in options and options["validationFolder"]:
        validationFolder = options["validationFolder"]
    validationDir = os.path.join ( expRes.path, validationFolder )
    if not os.path.isdir ( validationDir ):
        logger.info ( f"Creating validation folder {validationDir}" )
        os.makedirs ( validationDir, exist_ok = True )
    dest = os.path.join ( validationDir, "validation.ini" )
    if os.path.realpath ( parfile ) == os.path.realpath ( dest ):
        return dest
    import shutil
    shutil.copyfile ( parfile, dest )
    logger.info ( f"copied parameter file {parfile} to {dest}" )
    return dest

def runForOneResult ( expRes, options : dict,
                      keep : bool, db,
                      parfile : Optional[str] = None ) -> None:
    """
    Run for one experimental result
    :param options: all flags in the "options" part of the ini file
    :param keep: keep temporary directories
    :param db: database, so we can check if ratio plots are desirable
    :param parfile: parameter (.ini) file, copied to the validation folder
    """
    expt0 = time.time()
    logger.info( f"--- {GREEN} validating {expRes.globalInfo.id} {RESET}" )
    # the symbols used by eval() when parsing axis expressions
    x, y, z, w = var ( "x y z w" )
    sqrts = expRes.globalInfo.sqrts.asNumber(TeV)
    if sqrts == int(sqrts): ## needed for run-specific tarballs
        sqrts = int(sqrts)
    rundir = f"{sqrts}TeV" # dirname of this run
    #Loop over pre-selected txnames:
    txnamesStr = []
    txnames = []
    for tx in expRes.getTxNames():
        if 'assigned' in tx.constraint:
            continue  #Skip not assigned constraints
        if tx.txName in txnamesStr:
            continue #Do not include a txname twice (if it appears in more than one dataset)
        txnames.append(tx)
        txnamesStr.append(tx.txName)

    if not txnames:
        logger.warning( f"No valid txnames found for {expRes} (not assigned constraints?)" )
        return
    copyParfileToValidationDir ( parfile, expRes, options )
    pretty = str(options["prettyPlots"]).lower()
    if pretty in [ "false", "no", "0" ]:
        pretty = False
    elif pretty in [ "true", "yes", "1" ]:
        pretty = True
    prettyorugly = [ pretty ]
    if pretty=="both":
        prettyorugly = [ True, False ]
    for itx,txname in enumerate(txnames):
        txnameStr = txname.txName
        txt0 = time.time()
        stype=""
        if combine:
            stype=" (combine) "
        logger.info( f"------ {GREEN} validating {txnameStr}{stype} {RESET}" )
        namedTarball = None
        if not tarfiles:
            tarfile = f"{txnameStr}.tar.gz"
        else:
            tarfile = os.path.basename(tarfiles[itx])
        if hasattr ( txname, "validationTarball" ):
            tarfile = txname.validationTarball
            namedTarball = tarfile
            if type(tarfile) == list:
                l=f"Database entry specifies validation tarballs: {','.join(tarfile)}. Will use them."
            else:
                l=f"Database entry specifies a validation tarball: {tarfile}. Will use it."
            logger.info( l )
        # tarfile = os.path.join(slhadir,tarfile)

        # flag needed to identify the case where axes are given
        # for named tarballs, but current axis is different
        hasCorrectAxis=False
        if options["generateData"] != False:
            tokens = tarfile
            if isinstance ( tokens, str ):
                tokens = [ tarfile ]
            #tokens = tarfile.split(";")
            for tf in tokens:
                tf = tf.strip()
                #  and not os.path.isfile(tarfile):
                fname_ = tf
                if ":" in tf:
                    _, fname_ = _splitNamedTarball ( tf )
                    #if options["axis"] in [ None, "None", "" ]:
                    #    options["axis"] = axis
                else:
                    hasCorrectAxis = True
                if fname_ == "skip": ## we are asked to skip this
                    tarfile = "skip"
                    continue
                tarfile = _resolveTarballPath ( slhadir, rundir, fname_ )
                if not os.path.isfile ( tarfile ):
                    logger.info( f'Missing {tarfile} file for {txnameStr}.' )
            # continue

        gkfactor = 1.
        #Define k-factors
        if txnameStr.lower() in kfactorDict:
            gkfactor = float(kfactorDict[txnameStr.lower()])

        if hasattr ( txname, "axesMap" ):
            axes = txname.axesMap
            if isinstance ( axes, str ):
                axes = eval ( axes )
            #print ( "eval", eval(axes) )
        #Loop over all axes:
        else:
            if not isinstance(txname.axes,list):
                axes = [txname.axes]
            else:
                axes = txname.axes
        if hasattr ( txname, "_axes" ):
            ## there is an implicit conversion for v2 to v3
            ## axes now, we want to override this here
            axes = txname._axes
        axisType = getAxisType(axes)
        axis = options["axis"]
        pnamedTarball = None
        if axis in [ None, "None", "" ]:
            ltarfile = tarfile
            for cax,ax in enumerate(axes):
                hasCorrectAxis_ = hasCorrectAxis
                # print ( "ax", ax)
                ax = str(eval(str(ax))) ## standardize the string
                kfactor = gkfactor
                fname_ = "none"
                if isinstance ( namedTarball, str ) and ":" in namedTarball:
                    myaxis, fname_ = _splitNamedTarball ( namedTarball )
                    myaxis = str ( eval ( myaxis ) )
                    if axisType == "v3":
                        myaxis = axisV2ToV3 ( myaxis )
                    if compareTwoAxes ( myaxis, ax ):
                        hasCorrectAxis_ = True
                        if os.path.join(slhadir,fname_) != tarfile and os.path.join(slhadir,rundir, fname_ ) != tarfile:
                            # different tarfile! change also ltarfile!
                            tarfile = _resolveTarballPath ( slhadir, rundir,
                                                            fname_ )
                            ltarfile = tarfile
                elif isinstance ( namedTarball, list ):
                    # looks like were given multiples
                    for nt in namedTarball:
                        if ":" in nt:
                            myaxis, fname_ = _splitNamedTarball ( nt )
                            if fname_ == "skip":
                                # spread the lore, we wish to skip this
                                pnamedTarball = fname_
                                if fname_ != tarfile:
                                    # different tarfile! change also ltarfile!
                                    tarfile = fname_
                                    ltarfile = tarfile
                                continue
                            if compareTwoAxes ( myaxis, ax ):
                                hasCorrectAxis_ = True
                                pnamedTarball = fname_
                                if os.path.join(slhadir,fname_) != tarfile and os.path.join(slhadir,rundir, fname_ ) != tarfile:
                                    tarfile = _resolveTarballPath ( slhadir,
                                            rundir, fname_ )
                                    ltarfile = tarfile
                                break
                if fname_ in kfactorDict:
                    # print ( "namedTarball", namedTarball, "ax", ax )
                    if isinstance ( namedTarball, str ) and ":" in namedTarball:
                        myaxis, fname_ = _splitNamedTarball ( namedTarball )
                        if compareTwoAxes ( myaxis, ax ):
                            kfactor = float(kfactorDict[fname_])
                            logger.info ( f"kfactor {kfactor} given specifically for tarball {fname_} axis {myaxis}" )
                    else:
                        kfactor = float(kfactorDict[fname_])
                        logger.info ( f"kfactor {kfactor} given specifically for tarball {fname_}" )
                localopts = _localOptionsWithRanges ( options, txname, ax )
                if namedTarball != "skip":
                    pnamedTarball = namedTarball
                    if not hasCorrectAxis_:
                        pnamedTarball = None
                        if os.path.join(slhadir,f"{txnameStr}.tar.gz") != tarfile and os.path.join(slhadir,rundir,f"{txnameStr}.tar.gz") != tarfile:
                            tarfile = _resolveTarballPath ( slhadir, rundir,
                                    f"{txnameStr}.tar.gz" )
                            ltarfile = tarfile

                if tarfile == "skip":
                    logger.info ( f"skipping {expRes}:{txnameStr}:{ax}" )
                    continue
                re = None
                datafile = None
                for p in prettyorugly:
                    if cax < len(axes)-1: ## not the last run!!!
                        keep = True # we keep stuff
                    re = validatePlot(expRes,txnameStr, ax, ltarfile, localopts,
                        db, kfactor, p, combine, namedTarball = pnamedTarball,
                        keep = keep )
                    if not re:
                        logger.warning ( f"could not validate {expRes}:{txnameStr}:{ax}, skipping" )
                        break
                    if re.currentSLHADir != None:
                        ltarfile = re.currentSLHADir ## keep stuff!
                    # if not ":" in namedTarball:
                    localopts["generateData"]=False
                    validationDir = re.getValidationDir ( None )
                    datafile = re.getDataFile(validationDir)

                if not re:
                    continue
                createRedBlackPlot ( expRes, txnameStr, ax, db, slhadir,
                        options, kfactor, namedTarball, keep, combine )
                checkForRatioPlots ( expRes, txnameStr, ax, db, combine,
                        localopts, datafile, re.niceAxes )
                checkForBestSRPlots ( expRes, txnameStr, ax, db, combine,
                        localopts, datafile, re )
        else: # axis is not None
            ax = str(eval(axis)) ## standardize the string
            if isinstance ( namedTarball, str ) and ":" in namedTarball:
                myaxis, fname_ = _splitNamedTarball ( namedTarball )
                if fname_ == "skip":
                    tarfile = "skip"
                else:
                    myaxis = str ( eval ( myaxis ) )
                    if compareTwoAxes ( myaxis, ax ):
                        tarfile = _resolveTarballPath ( slhadir, rundir,
                                                        fname_ )
                        hasCorrectAxis = True
            if isinstance ( namedTarball, list ):
                # looks like were given multiples
                for nt in namedTarball:
                    if ":" in nt:
                        myaxis, fname_ = _splitNamedTarball ( nt )
                        if fname_ == "skip":
                            tarfile = "skip"
                            continue
                        myaxis = str ( eval ( myaxis ) )
                        if compareTwoAxes ( myaxis, ax ):
                            tarfile = os.path.join(slhadir,fname_)
                            hasCorrectAxis = True
                            break
            ## we need "local" options, since we switch one flag
            if pnamedTarball != "skip":
                pnamedTarball = namedTarball
            if not hasCorrectAxis and pnamedTarball != "skip":
                pnamedTarball = None
                tarfile = _resolveTarballPath ( slhadir, rundir,
                                                f"{txnameStr}.tar.gz" )
            localopts = _localOptionsWithRanges ( options, txname, ax )
            for p in prettyorugly:
                validatePlot( expRes,txnameStr,ax,tarfile, localopts, db,
                              gkfactor, p, combine, namedTarball = pnamedTarball,
                              keep = keep )
                localopts["generateData"] = False
        dt = (time.time()-txt0)/60.
        print( f"{RED}finished {txnameStr} validated in  {dt:.1f} min {RESET}")
    dt = (time.time()-expt0)/60.
    id = expRes.globalInfo.id
    print( f"{RED}finished {id} validated in {dt:.1f} min {RESET}" )

def run ( expResList : list, options : dict,
          keep : bool, db,
          parfile : Optional[str] = None ) -> None:
    """
    Loop over experimental results and validate plots
    :param options: all flags in the "options" part of the ini file
    :param keep: keep temporary directories
    :param db: database, so we can check if ratio plots are desirable
    :param parfile: parameter (.ini) file, copied to the validation folder
    """
    for expRes in expResList:
        ## FIXME here we could remove the mlModels entry
        if options["removeMLModels"] and \
                hasattr ( expRes.globalInfo, "statModels" ):
            logger.info ( f"{RED}removing statModels as requested!{RESET}" )
            ### FIXME this is wrong!!
            for setName,model_types in expRes.globalInfo.statModels.items():
                newModels = []
                for model_type in model_types:
                    mtype = model_type[0]
                    if mtype == "onnx":
                        expRes.globalInfo.cachedModels.pop ( model_type )
                    else:
                        newModels.append ( model_type )
                if len(newModels)==0:
                    expRes.globalInfo.statModels.pop ( setName )
                else:
                    expRes.globalInfo.statModels[setName] = newModels
        runForOneResult ( expRes, options, keep, db, parfile = parfile )

def main(analysisIDs,datasetIDs,txnames,dataTypes,kfactorDict,slhadir,databasePath,
         options : dict, tarfiles=None,verbosity : str ='error',
         combine : bool =False, force_load : Optional[str]= None,
         keep : bool = False, parfile : Optional[str] = None ) -> None:
    """
    Generates validation plots for all the analyses containing the Txname.

    :param analysisIDs: list of analysis ids ([CMS-SUS-13-006,...])
    :param dataType: dataType of the analysis (all, efficiencyMap or upperLimit)
    :param txnames: list of txnames ([TChiWZ,...])
    :param slhadir: Path to the folder containing the txname .tar.gz files
    :param databasePath: Path to the SModelS database
    :param kfactorDict: kfactor dictionary to be applied to the theory cross-sections
                        (e.g. {'TChiWZ' : 1.2, 'T2' : 1.,..})
    :param tarfiles: Allows to define a specific list of tarballs to be used.
                     The list should match the txnames list.
                     If set to None, it will use the default file (txname.tar.gz).
    :param verbosity: overall verbosity (e.g. error, warning, info, debug)
    :param combine: combine signal regions, or use best signal region
    :param force_load: force loading the text database ("txt"), or the
           binary database ("pcl"), dont force anything if None
    :param keep: keep temporary directories
    :param parfile: parameter (.ini) file, copied to the validation folder
    """
    databasePath = os.path.expanduser ( databasePath )

    if not os.path.isdir(databasePath):
        logger.error(f'{databasePath} is not a folder')

    ## to mark the points of the data grid
    import smodels.experiment.txnameObj
    smodels.experiment.txnameObj.TxNameData._keep_values = True

    if "TGQ12" in txnames:
        print ( "[runValidation] we have TGQ12, turning overlap check off" )
        import smodels.experiment.datasetObj
        smodels.experiment.datasetObj._complainAboutOverlappingConstraints = False

    try:
        buPath = databasePath
        if os.path.exists ( os.path.join ( databasePath, "validation.pcl" ) ):
            logger.info ( f"{RED}found a validation.pcl file in {databasePath}! Will use it! Make sure it is not outdated!{RESET}" )
            buPath = os.path.join ( databasePath, "validation.pcl" )
        db = Database( buPath, force_load,subpickle = True )
    except Exception as e:
        logger.error( f"Error loading database at {databasePath}" )
        logger.error( f"Error: {type(e)}, {str(e)}" )
        import traceback
        print ( traceback.format_exc() )
        sys.exit()

    mentionJobId = "..."
    if "SLURM_JOBID" in os.environ:
        jobid = os.environ["SLURM_JOBID"]
        mentionJobId = f"under job {jobid}"

    logger.info( f'-- Running validation {mentionJobId}')

    #Select experimental results, txnames and datatypes:
    expResList = db.getExpResults( analysisIDs, datasetIDs, txnames,
                  dataTypes, useNonValidated=True )

    if not expResList:
        logger.error( f"No experimental results found for {','.join(analysisIDs)}:{','.join(datasetIDs)} [{','.join(txnames)}:{','.join(dataTypes)}]")

    if options["ncpus"] <= 0:
        from smodels.base import runtime
        options["ncpus"] = runtime.nCPUs() + options["ncpus"]
        if options["ncpus"] < 1: # cannot be less than 1
            options["ncpus"] = 1

    tval0 = time.time()
    run ( expResList, options, keep, db, parfile = parfile )
    dt = (time.time()-tval0)/60.
    logger.info( f"\n\n-- Finished validation in {dt:.1f} min." )

def updateOptions ( options : dict, parser, section : str = "options" ) -> None:
    """ update the default options with the content from the config file """
    for option,default in options.items():
        otype = type(default)
        if parser.has_option(section,option):
            if otype == bool:
                options[option] = parser.getboolean(section,option)
            if otype == int:
                options[option] = parser.getint(section,option)
            if otype == float:
                options[option] = parser.getfloat(section,option)
            if otype in [ type(None), str ]:
                # if default is none, we assume its actually a string
                options[option] = parser.get(section,option)

def doGenerate ( parser ) -> Optional[bool]:
    """ determine if we do want to force generation of data (True),
    explicitly do not generate any data (False), or generate only on-demand
    (None) """
    if parser.has_section("options") and parser.has_option("options","generateData"):
        generateData = parser.get("options", "generateData")
        if generateData in [ None, True, False ]:
            return generateData
        if generateData.lower() in [ "none", "ondemand" ]:
            return None
        if generateData.lower() in [ "true", "yes" ]:
            return True
        if generateData.lower() in [ "false", "no" ]:
            return False
        if not generateData in [ None, True, False ]:
            logger.error ( f"generateData value {generateData} is not understood. Set to 'ondemand'." )
            return None
    logger.info ( "generateData is not defined in ini file. Set to 'ondemand'." )
    return None

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Produces validation plots and data for the selected results")
    ap.add_argument('-p', '--parfile',
            help='parameter file specifying the validation options [validation_parameters.ini]', default='./validation_parameters.ini')
    ap.add_argument('-f', '--force_build', action="store_true",
            help='force building of database pickle file (you may want to do this for the grid datapoints in the ugly plots)' )
    ap.add_argument('-k', '--keep', action="store_true", help='keep temp dir' )
    ap.add_argument('-c', '--cont', action="store_true", help='continue a running production, i.e. dont remove running.dict file' )
    ap.add_argument('-s', '--show', action="store_true", help='show plots after producing them. tries a few viewers like timg, see, display. turning this on includes also the progress bar for production' )
    ap.add_argument('-v', '--verbose',
            help='specifying the level of verbosity (error, warning, info, debug) [info]',
            default = 'info', type = str)

    args = ap.parse_args()

    if not os.path.isfile(args.parfile):
        print( f"[runValidation] Parameters file ''{args.parfile}'' not found" )
        sys.exit(-1)
    else:
        print( f"[runValidation] Reading validation parameters from {args.parfile}" )

    parser = None
    try:
        parser = ConfigParser( inline_comment_prefixes=( ';', ) )
    except Exception:
        parser = SafeConfigParser()
    parser.read(args.parfile)

    #Add smodels and smodels-utils to path
    smodelsPath = parser.get("path", "smodelsPath", fallback = "../../smodels" )
    utilsPath = parser.get("path", "utilsPath", fallback = "../../smodels-utils" )
    sys.path.append(smodelsPath)
    sys.path.append(utilsPath)

    from smodels.experiment.databaseObj import Database
    from smodels.base.physicsUnits import TeV
    from validationHelpers import getAxisType, compareTwoAxes, axisV2ToV3
    from smodels.base.smodelsLogging import logger
    from smodels_utils.helper.terminalcolors import *

    from smodels.base import smodelsLogging
    smodelsLogging.setLogLevel( args.verbose )
    numeric_level = getattr ( logging, args.verbose.upper(), None )

    #Selected plots for validation:
    analyses = parser.get("database", "analyses")
    if analyses.find(";")>0:
        analyses = analyses[:analyses.find(";")]
    analyses = analyses.split(",")
    analyses = [ x.strip() for x in analyses ]
    txnames = parser.get("database", "txnames")
    if txnames.find(";")>0:
        txnames = txnames[:txnames.find(";")]
    txnames = txnames.split(",")
    txnames = [ x.strip() for x in txnames ]
    force_load = None
    if args.force_build:
        force_load = "txt"

    dataselector = "upperLimit"
    try:
        dataselector = parser.get("database", "dataselector")
    except NoOptionError:
        logger.warning ( "setting 'dataselector' in section 'database' to 'upperLimit'" )
    combine=False
    dataTypes = []
    datasetIDs = []
    selectors = dataselector.split(",")
    for s in selectors:
        s = s.strip()
        if s == "efficiencyMap":
            dataTypes += ['efficiencyMap']
            datasetIDs = ['all']
        elif s == "upperLimit":
            dataTypes += ['upperLimit']
            datasetIDs = ['all']
        elif s == "combined":
            dataTypes += ['efficiencyMap']
            datasetIDs = ['all']
            combine=True
        elif s == "all":
            dataTypes += ['all']
            datasetIDs = ['all']
        elif s == "tpredcomb":
            from validation import useTheoPredCombiner as validationObjs
            if numeric_level is not None:
                validationObjs.logger.setLevel(level=numeric_level)
            dataTypes += ['efficiencyMap']
            datasetIDs = ['all']
        else:
            dataTypes += ['efficiencyMap']
            datasetIDs += s.split(",")

    kfactorDict = dict(parser.items("kfactors"))
    slhadir = parser.get("path", "slhaPath")
    databasePath = parser.get("path", "databasePath")

    tarfiles = None
    if parser.has_option("path","tarfiles"):
        tarfiles = parser.get("path", "tarfiles")
        if not tarfiles or tarfiles == "None":
            tarfiles = None
        else:
            tarfiles = tarfiles.split(',')

    options = { "prettyPlots": "False", # ## only pretty plots, only ugly plots, or both
                "keepTopNSRs": 0, ## keep an ordered list of <n> most sensitive signal regions, needed for trimming and aggregating
                "drawChi2Line": False, # draw an exclusion line derived from chi2 values in green (only on pretty plot )
                "limitPoints": -1, ## limit the number of points to run on
                "axis": None, ## the axes to plot. If not given, take from exclusion_lines.json
                "style": "", # specify a plotting style, currently only
                "plotInverse": False, # 1d plots only, plot ul(mu), not r
                "limitsOnXSecs" : True, # 1d plots only, plot ul, not r
                "bestSRPlots": True, ## create best SR plots if meaningful
                "addLogo": True, ## add SModelS logo to 1D and bestSR plots (and reproduce commands)
                # "" and "sabine" are known
                # style "sabine": SR label "pyhf combining 2 SRs" gets moved to
                # top left corner of temperature p lot in pretty print
                "legendplacement": "automatic", # specify how the legend is placed
                # one of: top left, top right, auto [top right]
                "weightedAgreementFactor": False,
                ## do we weight the points for the agreement factor?
                "extraInfo": False, ## add extra info to the plot?
                "validationFolder": "validation", # you can change the folder that stores the validation files
                "useFullJsonLikelihoods": False, # if 'jsonFiles_FullLikelihood' is given, use this entry instead of 'jsonFiles'
                "forceOneD": False, # force the plot to be interpreted as 1d
                "tempdir": None, ## specify the name of the tempdir, if you wish
                "timeOut": 5000, # change the timeout per point, in seconds
                "pngPlots": True, ## also png plots?
                "recordPlotCreation": False, ## record the plot creation?
                "pdfPlots": True, ## also pdf plots?
                "significances": False, ## significance plot instead of ul plot?
                "continue": False, ## continue old productions
                "ratio_comment": None, ## comment in ratio plot
                "expectationType": "aposteriori",
                "spey": False, ## use spey statistics
                "writeoutyields": False, ## write out the yields, for NNs
                "databasepath": "../../smodels-database", ## smodels database
                # "expectationType": "prior", # the expectation type used for eULs
                "minmassgap": 2.0, ## the min mass gap in SModelS
                "minmassgapISR": 1.0, ## the min mass gap for ISR in SModelS
                "sigmacut": 0.000000001, ## sigmacut in SModelS
                "useTevatronCLsConstruction": False, ## use tevatron CLs construction
                "asimovIsExpected": False, ## asimov data is expected data (for comparison pyhf <-> nn)
                "moreNLLs": True, ## write out also nllA, nllE, nllEA
                "maxcond": 1.0, ## maximum allowed condition violation in SModelS
                "promptWidth": 1.1, ## particles with width above this value in GeV are considered stable
                "drawExpected": "auto", ## draw expected exclusion lines (True,False,auto)
                "preliminary": "False", ## add label 'preliminary' to plot?
                "model": "default", ## which model to use (default = mssm)
                "show": False, ## show image after producing it?
                "interpolationType": "cubic", ## interpolation type for matplotlib plots (linear, nearest, cubic)
                "ncpus": -4, ## number of processes, if zero or negative, subtract that number from number of cores on the machine.
                "createSModelSExclJson": True, #create SModelS Exclusion JSON file, similar to offical exclusion_lines.json file
                "errorsForR": True, # for the expected UL values, do we want a one-sigma band?
                "nnErrors": False, # shall we get the heteroskedastic errors?
                "removeMLModels": False, # remove existing ML models, run with full models instead
    }

    options["continue"]=args.cont

    # some options receive special treatment
    if parser.has_section("options"):
        updateOptions ( options, parser )
        if parser.has_option("options","drawExpected"):
            drawExpected = parser.get("options","drawExpected")
            if drawExpected in [ "1", "true", "True", True, 1, "yes" ]:
                drawExpected = True
            if drawExpected in [ "0", "false", "False", False, 0, "no" ]:
                drawExpected = False
            options["drawExpected"] = drawExpected
        else:
            options["drawExpected"] = "auto"
        if parser.has_option("options","keepTopNSRs"):
            options["keepTopNSRs"] = parser.getint("options", "keepTopNSRs" )
            if dataselector in [ "combined", "upperLimit" ] and options["keepTopNSRs"]>0:
               logger.warning ( f"you selected dataselection ''{dataselector}'' but also chose to keepTopNSRs={options['keepTopNSRs']}. The feature ''keepTopNSRs'' will only work with dataselection ''efficiencymap'', not with ''{dataselector}'. You have been warned." )
        else:
            if dataselector in [ "efficiencyMap" ]:
                options["keepTopNSRs"] = 10 ## for effiency maps we want that per default
        if parser.has_option("options","prettyPlots"):
            spretty = parser.get("options", "prettyPlots" ).lower()
            if spretty in [ "true", "yes", "1" ]:
                options["prettyPlots"] = True
            if spretty in [ "*", "all", "both" ]:
                options["prettyPlots"] = "both"
            if options["prettyPlots"] == False and spretty in [ "none", "neither", "dontplot" ]:
                options["prettyPlots"] = None
            if spretty in [ "dictonly" ]:
                options["prettyPlots"] = "dictonly"
            if options["prettyPlots"] == False and spretty not in [ "false", "0", "no", "dictonly" ]:
                logger.error ( f"prettyPlots {spretty} unknown" )
                sys.exit()

        if parser.has_option("options","legendplacement"):
            options["legendplacement"] = parser.get("options", "legendplacement")
            options["legendplacement"] = options["legendplacement"].\
                replace("'","").replace('"',"").lower().strip()

    if options["style"].count("; ")>1 or options["style"].count(" ;")>1:
        logger.warning ( f"found more than one semicolon with space in style field ''{options['style']}''. Please check if you didnt add one space too many!" )
    ## Set to True to run SModelS on the slha files. If False, use the already
    ## existing *.py files in the validation folder. If None or
    ## 'ondemand', produce data only if none are found

    moreNLLs = False
    if "moreNLLs" in options:
        moreNLLs = options["moreNLLs"]
    if moreNLLs:
        import extendedPythonPrinter
    from validation import validationObjs, graphsValidationObjs

    options["generateData"] = doGenerate ( parser )

    if args.show:
        options["show"]=True

    if "spey" in options and options["spey"]==True:
        from smodels.base import runtime
        if "spey" in runtime._experimental:
            runtime._experimental["spey"]=True
        else:
            logger.error ( "asked for spey but don't see any support for it in this SModelS version" )
            sys.exit()

    if "writeoutyields" in options and options["writeoutyields"]==True:
        from smodels.base import runtime
        if "writeoutyields" in runtime._experimental:
            runtime._experimental["writeoutyields"]=True
        else:
            logger.error ( "asked for writeoutyields but don't see any support for it in this SModelS version" )
            sys.exit()


    #Run validation:
    main( analyses,datasetIDs,txnames,dataTypes,kfactorDict,slhadir,databasePath, 
          options, tarfiles,args.verbose.lower(), combine, force_load, args.keep,
          parfile = args.parfile )
