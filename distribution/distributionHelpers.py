#!/usr/bin/env python3

"""
.. module:: distributionHelpers
   :synopsis: functions that help with tarball creation

.. moduleauthor:: Wolfgang Waltenberger <wolfgang.waltenberger@gmail.com>

"""
import subprocess, os, glob, time
from smodels.experiment.databaseObj import Database
from pathlib import Path
from typing import Union
from smodels_utils.helper.terminalcolors import *

def comment( text : str, urgency : str = "warn" ):
    """ comment on what you are doing """
    urgency = urgency.lower()
    col=""
    pre=""
    if "err" in urgency:
        pre="ERROR: "
        col=RED
    if "warn" in urgency:
        col=YELLOW
    if not "deb" in urgency:
        print( f"{col}[{time.asctime()}] {pre}{text} {RESET}" )
    f=open("./create.log","at")
    f.write( f"[{time.asctime()}] {text}\n" )
    f.close()
    if col == RED:
        sys.exit(-1)

def runCmd ( cmd : str, prtMsg : bool = True ):
    """ run a certain command """
    cmd=cmd.strip()
    if prtMsg:
        print( f"{GREEN}[cmd] {cmd}{RESET}" )
    f=open("/tmp/create.log","a")
    f.write( f"cmd: {cmd}\n" )
    # print('CMD=',cmd)
    o=(subprocess.check_output( cmd, shell=True )).decode("utf-8")
    if len(o)>0:
        print(f"{CYAN}[distribution] {o:>.80}" )
        f.write( f"{o!s}{RESET}\n" )
    f.close()
    return str(o)


def clearGlobalInfo( filename : str ):
    """ tidy up a given global info file """
    # print ( "[createTarballs] checking", filename )
    f=open(filename)
    lines=f.readlines()
    f.close()
    # fname = "/tmp/tmp.txt"
    fname = "/dev/shm/tmp.txt"
    g=open( fname,"wt")
    skip = [ "publishedData", "comment", "private", "checked", "xrange", \
             "susyProcess", "dataUrl", "validationTarball", "yrange",
             "bsmProcess", "resultType" ]
    skip.append ( "modelMeta" )
    # skip.append( "prettyName" )
    # skip.append( "validated" )
    # skip.append( "axes" )
    # skip.append( "figureUrl" )
    def contentOf ( line : str ) -> str:
        """ the line stripped of comments and trailing whitespace, i.e.
            what smodels.experiment.expAuxiliaryFuncs.concatenateLines
            operates on """
        p1 = line.find("#")
        if p1 >= 0 and ( p1 == 0 or line[p1-1] != "\\" ):
            line = line[:p1] # strip off comment
        return line.rstrip()
    skipping = False ## are we in the middle of skipping a multi-line entry?
    endsWithContinue = False ## does the previous line end with "," or "\"?
    for line in lines:
        if line.find("#") == 0:
            continue # full-line comments are dropped, but do not break up blocks
        content = contentOf ( line )
        if skipping:
            if content == "":
                continue # blank line, does not break up the block
            ## followup lines of the entry we are skipping are those that
            ## start with whitespace, tab, or "}", or that follow a line
            ## ending with a comma or backslash -- the very definition of
            ## a concatenation, cf.
            ## smodels.experiment.expAuxiliaryFuncs.concatenateLines
            if content.startswith((" ", "\t", "}")) or endsWithContinue:
                endsWithContinue = content.endswith((",", "\\"))
                continue
            skipping = False
        to_skip = False
        for s in skip:
            if line.find(s)==0:
                to_skip = True
        if to_skip:
            skipping = True
            endsWithContinue = content.endswith((",", "\\"))
            continue
        g.write( line )
    g.close()
    cmd = f"cp {fname} {filename}"
    runCmd( cmd, prtMsg=False )

def clearModels ( path : str, verbose : bool ):
    """ clear the jsons in the given path. look at globalInfo.txt
        which jsons get used. ditch the rest. """
    gI = f"{path}/globalInfo.txt"
    rpath = path[path.rfind("/")+1:]
    if not os.path.exists ( gI ):
        return
    usedModels = set()
    f = open ( gI, "rt" )
    lines = f.readlines()
    f.close()
    from smodels.experiment.expAuxiliaryFuncs import concatenateLines
    lines = concatenateLines ( lines )
    from icecream import ic
    for i,line in enumerate(lines):
        p1 = line.find("#")
        if p1 >= 0:
            line = line[:p1]
        line = line.strip()
        if line == "":
            continue
        if not "statModels:" in line:
            continue
        txt = line.replace( "statModels:","")
        #if not "jsonFiles:" in line and not "jsonFiles_FullLikelihood:" in line:
        #    continue
        #txt = line.replace("jsonFiles:","")
        #txt = txt.replace("jsonFiles_FullLikelihood:","")
        try:
            D = eval(txt)
        except Exception as e:
            D = {}
        for k, models in D.items():
            for model in models:
                usedModels.add ( model[1] )
    models = glob.glob ( f"{path}/*.json" )
    models += glob.glob ( f"{path}/*.onnx" )
    ctRemoved = 0
    for model in models:
        fname = os.path.basename ( model )
        remove = fname not in usedModels
        if remove:
            if verbose:
                ko = f"keeping only {','.join(usedModels)}"
                if len(usedModels)==0:
                    ko = "no pyhf models used"
                comment ( f"removing {fname} in {rpath}: {ko}" )
            ctRemoved += 1
            os.unlink ( model )
    if ctRemoved>0:
        comment ( f"removed {ctRemoved} model files in {rpath}", urgency="info" )

def hasNonValidated ( ers ):
    """ FIXME remove when not anymore used! """
    hasNonValidated = False
    for er in ers:
        dss = er.datasets
        for ds in dss:
            for txn in ds.txnameList:
                if txn.validated == False:
                    hasNonValidated = True
    return hasNonValidated

def removeNonValidated( db : Database, dirname : str = "database/" ):
    """ remove all non-validated analyses from text database """
    comment( f"starting removeNonValidated" )
    comment( "Now remove non-validated results." )
    ers = db.getExpResults ( useNonValidated = True )
    comment( f"Loaded the database with {len(ers)} results." )
    for er in ers:
        if hasattr( er.globalInfo, "private" ) and er.globalInfo.private:
            comment( f"{er.globalInfo.id} is private. delete!" )
            cmd = f"rm -r {er.path}"
            runCmd( cmd )
        else:
            hasDataSets=False
            for dataset in er.datasets:
                hasTxNames=False
                for txn in dataset.txnameList:
#                    if txn.validated in [ None, False ]:
                    if txn.validated in [ False ]:
                        comment( f"{er}/{dataset}:: {txn} is not validated. Delete it." )
                        cmd=f"rm '{txn.path}'"
                        runCmd( cmd )
                    else:
                        hasTxNames=True
                if not hasTxNames:
                        comment( f"{str(er)[:100]}/{str(dataset)[:100]} has no validated txnames. remove folder." )
                        cmd = f"rm -r '{dataset.path}'"
                        files = glob.glob ( f"{dataset.path}/T*txt" )
                        # print ( f"@@@ removing {dataset.path}" )
                        # print ( f"@@@ files are {files}" )
                        # import sys, IPython; IPython.embed( colors = "neutral" ); sys.exit()
                        if len ( files ) == 0:
                            runCmd( cmd )
                if hasTxNames:
                    hasDataSets=True
            if not hasDataSets:
                comment( f"{str(er)[:100]} has no validated datasets. remove folder." )
                cmd = f"rm -rf {er.path}"
                runCmd( cmd )
    base = db.subs[0].url
    # comment( "base=%s" % base )
    for tev in os.listdir( base ):
        fullpath = os.path.join( base, tev )
        if not os.path.isdir( fullpath ):
            continue
        tevHasResults=False
        for experiment in os.listdir( fullpath ):
            exppath = os.path.join( fullpath, experiment )
            if not os.path.isdir( exppath ):
                continue
            if os.listdir( exppath ) == []:
                comment( f"{tev}/{experiment} is empty. Delete it!" )
                cmd = f"rm -rf {exppath}"
                runCmd( cmd )
            else:
                tevHasResults=True
        if not tevHasResults:
            comment( f"{tev} is empty. Delete it!" )
            cmd = f"rm -rf {fullpath}"
            runCmd( cmd )
    return db

def createDatabase ( dirname : str = "database/", reuse : bool = True ):
    """ very simple convenience function to centrally load database """
    load = "txt"
    if reuse:
        load = None
    comment( f"Now build the database pickle file: {dirname}" )
    db = Database( f"{dirname}/smodels-database", force_load = load,
                  progressbar=True )
    return db

def moveNonAggregated( db : Database, dirname : str = "database/", 
                       destination : str = "smodels-nonaggregated/" ):
    """ move all non-aggregated analyses from
        database, and into smodels-nonaggregated """
    comment( f"starting moveNonAggregated" )
    if not os.path.exists ( destination ):
        os.mkdir ( destination )
    from smodels_utils.helper.databaseManipulations import filterNonAggregatedFromList
    # print ( f"now i need to remove all non-aggregated from {str(db)} dirname is {dirname} reuse is {reuse}" )
    ers = db.getExpResults ( useNonValidated = True )
    nonaggregated = filterNonAggregatedFromList ( ers, invert=True )
    comment( f"now filtering non aggregated: {len(nonaggregated)}/{len(ers)}" )
    for na in nonaggregated:
        path = na.globalInfo.path
        sqrts = float ( na.globalInfo.sqrts.asNumber() )
        if sqrts < 13.1:
            sqrts = int ( sqrts )
        from smodels_utils.helper.various import getCollaboration
        collaboration = getCollaboration ( na.globalInfo.id )
        path = path.replace ( "/globalInfo.txt", "" )
        newpath = f"smodels-nonaggregated/{sqrts}TeV/{collaboration}/"
        pathmaker = Path ( newpath )
        pathmaker.mkdir ( parents=True, exist_ok=True )
        cmd = f"mv {path} {newpath}"
        o = subprocess.getoutput ( cmd )
        print ( f"(re)moving {cmd}: {o}" )
        if os.path.exists ( path ):
            # if we couldnt move, we delete
            cmd = f"rm -r {path}"
    tarball = "../smodels-nonaggregated.tar.gz"
    tarmaker = f"cd smodels-nonaggregated; tar czvf {tarball} ./"
    o = subprocess.getoutput ( tarmaker )
    comment ( f"created {tarball}" )
    return db

def cloneDatabase( tag : str = "3.1.0", dirname : os.PathLike = "database/",
       pretend : bool = False ):
    """
    Execute 'git clone' to retrieve the database.
    """
    dbversion = tag
    comment( "git clone the database(this might take a while)" )
    pathmaker = Path ( dirname )
    pathmaker.mkdir ( parents=True, exist_ok=True )
    ## "v" is not part of semver
    #cmd = "cd %s; git clone -b v%s git+ssh://git@github.com/SModelS/smodels-database.git"  % \
    if False:
        dbversion = "develop"
    cmd = f"cd {dirname}; git clone --depth 1 -b {dbversion} git+ssh://git@github.com/SModelS/smodels-database.git"

    if pretend:
        cmd = f"cd {dirname}; cp -a ../../../smodels-database-v{dbversion} smodels-database"
    runCmd( cmd )

    comment( "create hep json file" )
    import createHepJson
    # createHepJson.create ( f"{dirname}/smodels-database", f"{dirname}/smodels-database/smodels-analyses.json" )

    comment( "remove cruft" )
    ## remove cruft
    rmcmd = f"cd %s/smodels-database; " \
            "rm -rf .git .gitignore *.sh *.tar *.pyc; find *.py ! -name 'databaseParticles.py' -type f -exec rm -f {} +" % \
            ( dirname )
    runCmd( rmcmd )

def clearGlobalInfos( path : str ):
    """ clear all globalInfos.txt files under path """
    walker = os.walk(path)
    for record in walker:
        File=record[0]
        # print( "record=",record )
        for i in record[2]:
            if i[0]=="T" and i[-4:]==".txt":
                fullpath = os.path.join( File, i )
                clearGlobalInfo( fullpath )
        gIpath = os.path.join( File, "globalInfo.txt" )
        if os.path.exists( gIpath ):
            clearGlobalInfo( gIpath )

if __name__ == "__main__":
    # intended to be whatever it is you need right now
    cloneDatabase ( )
    db = createDatabase ( )
    removeNonValidated ( db )
    moveNonAggregated ( db )
