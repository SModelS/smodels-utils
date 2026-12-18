#!/usr/bin/env python3

"""
.. module:: validationObjsBase
   :synopsis: Base class for ValidationPlot and GraphsValidationPlot

.. moduleauthor:: Andre Lessa <lessa.a.p@gmail.com>
.. moduleauthor:: Wolfgang Waltenberger <wolfgang.waltenberger@gmail.com>

"""

from typing import Union, List, Dict, Optional
try:
    from smodels.statistics import nnInterface
except ImportError:
    print ( "[validationObjsBase] no nnInterface found -- are you on an old SModelS version?" )

#import logging
import numpy as np
try:
    from smodels.theory.auxiliaryFunctions import rescaleWidth
except ImportError:
    from backwardCompatibility import rescaleWidth
import os, time, sys, copy, tarfile, tempfile, random, glob, shutil
from validationHelpers import getDefaultModel, showPlot, \
         streamlineValidationData, equal_dicts, intifyAxesTitle, \
         intifyAxesValues
from smodels.matching import modelTester
from validationHelpers import point_in_hull
from plottingFuncs import getExclusionCurvesFor
from smodels_utils.helper.terminalcolors import *
from smodels.base.smodelsLogging import logger
from smodels.experiment.databaseObj import Database
from smodels_utils.helper.various import round_to_n
from validationHelpers import getAxisType, axisV2ToV3

#logger = logging.getLogger(__name__)
#logger.setLevel(level=logging.INFO)

complaints = { "NoResultsFor": 0 }

class ProgressBarHandler:
    """ a class to handle everything around the progressbar """
    def __init__ ( self, pidfile : str = ".p.@@MOTHERPID@@.pid" ) -> None:
        self.motherpid = os.getpid()
        pidfile = pidfile.replace("@@MOTHERPID@@",f"{self.motherpid}")
        self.pidfile = pidfile
        import multiprocessing as mp
        mp.set_start_method("spawn", force=True)
        # in every run, remove files older than 24 hours
        self.removeStalePidFiles ( 24. )

    def readPid ( self ) -> Optional[int]:
        """ read the progressbar pid from the pid file """
        if not os.path.exists ( self.pidfile ):
            return None
        try:
            with open( self.pidfile, "rt" ) as f:
                d = eval ( f.read() )
                pid = d
                if type(d)==dict:
                  pid = d["pid"]
                return pid
        except Exception: # broken or half-written pid file
            pass
        return None

    def removeStalePidFiles ( self, max_hours : float = 24 ) -> None:
        """ all pid files that are older than max_hours,
        remove them.
        """
        files = glob.glob ( ".p.*.pid" )
        t0 = time.time()
        from pathlib import Path
        for fname in files:
            try:
                with open ( fname, "rt" ) as f:
                    d = eval ( f.read() )
                if isinstance ( d, dict ):
                    age = t0 - d["time"]
                else: # old format, only stored the pid
                    age = t0 - os.path.getmtime ( fname )
            except Exception:
                # broken or being written by a concurrent run: leave it alone
                continue
            # age is in seconds, max_hours in hours
            if age > max_hours * 60. * 60.:
                Path ( fname ).unlink ( missing_ok = True )

    def storePid ( self, pid : int ) -> None:
        """ store the pid of the progress bar in self.pidfile,
        so the other process can kill it. """
        tmpfile = self.pidfile + f".tmp{self.motherpid}"
        with open ( tmpfile, "wt" ) as f:
            f.write ( f"{{'pid': {int(pid)}, 'time': {time.time()}}}\n" )
        # atomic rename, so concurrent runs never see a half-written file
        os.replace ( tmpfile, self.pidfile )

    def rmFile ( self ) -> None:
        """ remove the pid file, if it exists """
        if os.path.exists ( self.pidfile ):
            try:
                os.unlink ( self.pidfile )
            except Exception:
                pass

    def startProgressBar ( self, dirs : list, nmax : Optional[int] = None,
            delay : float = 5. ) -> None:
        """ fork a child process that shows the progress bar for 'dirs',
        and store its pid in self.pidfile, so killProgressBar() can
        terminate it again. The mother process returns immediately.

        The child exits immediately (os._exit) when it is terminated:
        it must not attempt a regular exit, since it inherits the
        mother's atexit handlers, and some of them (e.g. onnxruntime's)
        can deadlock forever in a forked child. This is safe because
        any resource the child could leak - most notably the semaphore
        of tqdm's write lock - is disabled before use, see below.
        """
        ## kill a stale progress bar of an earlier plot, if any
        self.killProgressBar()
        pid = os.fork()
        if pid != 0:
            ## the mother knows the child's pid straight away, so it can
            ## store it in the pid file without any race
            self.storePid ( pid )
            return
        ## from here on, we are in the child process.
        # tqdm by default creates a multiprocessing.RLock (a POSIX named
        # semaphore, tracked by the multiprocessing resource tracker) as
        # part of its write lock. This child shares nothing with the
        # mother process, so it does not need it - and when this process
        # is killed, an unregistered semaphore leaks and the resource
        # tracker warns about leaked semaphore objects at shutdown.
        # Disable it before any bar is created:
        mpLockDisabled = False
        try:
            from tqdm.std import TqdmDefaultWriteLock
            TqdmDefaultWriteLock.mp_lock = None
            mpLockDisabled = True
        except Exception:
            pass
        import signal
        def _sigHandler ( signum, frame ):
            """ exit immediately, do not run the mother's atexit handlers """
            if mpLockDisabled:
                os._exit ( 0 )
            raise SystemExit ( 0 )
        signal.signal ( signal.SIGTERM, _sigHandler )
        ## watch the mother: if it dies, we should not linger as an
        ## orphaned progress bar, but exit as well.
        def _motherAlive ( pid : int ) -> bool:
            """ check /proc: a zombie or vanished mother counts as dead """
            try:
                with open ( f"/proc/{pid}/stat", "rt" ) as f:
                    # comm may contain spaces/parens, state follows it
                    state = f.read().rsplit ( ")", 1 )[-1].split()[0]
            except Exception:
                return False
            return state != "Z"
        def _watchMother ( motherpid : int ) -> None:
            while _motherAlive ( motherpid ):
                time.sleep ( 2 )
            os.kill ( os.getpid(), signal.SIGTERM )
            time.sleep ( 2 )
            os._exit ( 0 ) # the SIGTERM handler may not run, be safe
        import threading
        threading.Thread ( target=_watchMother,
                args=(self.motherpid,), daemon=True ).start()
        try:
            time.sleep ( delay ) ## wait a little
            from progress import Progress
            Progress ( dirs = dirs, nmax = nmax )
        except SystemExit:
            pass
        except BaseException as e:
            logger.error ( f"[ProgressBarHandler] progress bar stopped: {e}" )
        ## exit immediately, never run the mother's code or its inherited
        ## atexit handlers (cf. docstring). Only if we failed to disable
        ## tqdm's semaphore above, try a regular exit, so that the
        ## semaphore can still be unregistered:
        if mpLockDisabled:
            os._exit ( 0 )
        sys.exit ( 0 )

    def killProgressBar ( self ) -> None:
        """ kill the progressbar """
        pid = self.readPid()
        if pid == None:
            return
        print ( f"\n[ProgressBarHandler] killing progress bar {pid} (mother pid {self.motherpid})" )
        import psutil
        try:
            if psutil.pid_exists ( pid ):
                p = psutil.Process ( pid )
                if p.ppid() != self.motherpid:
                    ## the pid was recycled by an unrelated process,
                    ## do not kill it.
                    logger.warning ( f"[ProgressBarHandler] {YELLOW}pid {pid} is not a child of {self.motherpid} anymore, not killing it.{RESET}" )
                else:
                    p.terminate()
                    try:
                        # wait for the child to die and reap it, so we don't
                        # accumulate zombie processes over long runs
                        p.wait ( timeout = 3 )
                    except psutil.TimeoutExpired:
                        logger.warning ( f"[ProgressBarHandler] progress bar {pid} did not react to SIGTERM, killing it." )
                        p.kill()
                        p.wait ( timeout = 10 )
        except psutil.NoSuchProcess:
            pass
        self.rmFile()

def sortAxesKeys ( axes ):
    """ return axes with the keys sorted lexicographically, if axes is a
    dictionary. Otherwise return axes unchanged.

    This is used when writing the validation dictionary files, so that the
    "axes" entries have a stable, sorted ordering.
    """
    if not isinstance ( axes, dict ):
        return axes
    try:
        keys = sorted ( axes.keys() )
    except TypeError: # mixed key types cannot be compared directly
        keys = sorted ( axes.keys(), key = str )
    return { k: axes[k] for k in keys }

def sha1sum(filename : os.PathLike ) -> str:
    """ get sha1 hash sums for the tarballs
    :returns: sha1 hashsum
    """
    import hashlib
    h  = hashlib.sha1() # 256 is safer but longer
    b  = bytearray(128*1024)
    mv = memoryview(b)
    with open(filename, 'rb', buffering=0) as f:
        while n := f.readinto(mv):
            h.update(mv[:n])
    return h.hexdigest()

class ValidationObjsBase():
    """
    The base class for ValidationPlot and GraphsValidationPlot, as they share much
    of their code.
    """

    ## SModelS output format used by getDataFromPlanes (2 = v2, 3 = v3)
    outputFormat : int = 2
    ## minimum number of results before leadingDSes are stored
    leadingDSThreshold : int = 0

    def _determineDatabasePath ( self, ExptRes, anaID : str,
            databasePath : Optional[str] ) -> str:
        """ determine the SModelS database folder.

        If no explicit path is given, it is guessed from the path of the
        experimental result.

        :param ExptRes: the experimental result, used to guess the path
        :param anaID: the analysis id of ExptRes
        :param databasePath: explicitly given database folder, or None
        :return: path to the database folder
        """
        if databasePath:
            if os.path.isdir(databasePath):
                return databasePath
            logger.error(f"Database folder {databasePath} does not exist")
            sys.exit()
        #Try to guess the path:
        path = ExptRes.path[:ExptRes.path.find(f"/{anaID}")]
        path = path[:path.rfind('/')]
        path = path[:path.rfind('/')+1]
        if not os.path.isdir(path):
            logger.error("Could not define databasePath folder")
            sys.exit()
        return path

    def super_init ( self, ExptRes, TxNameStr : str, Axes : str,
            db : Database, slhadir : Optional[str] = None,
            databasePath : Optional[str] = None, options : dict = {},
            kfactor : float = 1., namedTarball = None, keep : bool = False,
            combine : bool = False ) -> None:
        """ initialise the common state of a validation plot object.

        This is called from the subclasses' __init__ and performs the work
        that is shared between the v2 and v3 (graphs) validation plots.

        :param ExptRes: experimental result to validate
        :param TxNameStr: txname string, e.g. T2tt
        :param Axes: axes string describing the plane
        :param db: database object
        :param slhadir: folder or tarball containing the SLHA files
        :param databasePath: database folder, guessed from ExptRes if None
        :param options: validation options
        :param kfactor: global k-factor for the theory predictions
        :param namedTarball: tarball explicitly specified in the database
        :param keep: keep temporary directories
        :param combine: combine signal regions instead of using the best one
        """
        anaID = ExptRes.globalInfo.id
        self.databasePath = self._determineDatabasePath ( ExptRes, anaID,
                                                          databasePath )
        self.expRes = copy.deepcopy(ExptRes)
        self.db = db
        self.ct_nooutput = 0
        self.keep = keep
        self.runningDictFile = f"run_{anaID}.dict"
        self.runningDictLockFile = f"run_{anaID}.lock"
        if not options["continue"]:
            if os.path.exists ( self.runningDictFile ):
                try:
                    os.unlink ( self.runningDictFile )
                except FileNotFoundError:
                    pass
            if os.path.exists ( self.runningDictLockFile ):
                try:
                    os.unlink ( self.runningDictLockFile )
                except FileNotFoundError:
                    pass
        self.t0 = time.time()
        self.options = options
        self.limitPoints = self.options["limitPoints"]
        self.willRun = []
        self.txName = TxNameStr
        self.namedTarball = namedTarball
        self.axes = Axes.strip()
        self.slhaDir = None
        self.currentSLHADir = None
        self.outputDir = None # define an output directory
        self.data = []
        self.validationType = "unknown"
        self.officialCurves = self.getOfficialCurves( get_all = True,
                expected = False )
        self.expectedOfficialCurves = self.getOfficialCurves( get_all = True,
                expected = True )
        self.kfactor = kfactor
        self.combine = combine

        #Select the desired txname and corresponding datasets in the experimental result:
        for dataset in self.expRes.datasets:
            dataset.txnameList = [tx for tx in dataset.txnameList[:] if tx.txName == self.txName]
        self.expRes.datasets = [dataset for dataset in self.expRes.datasets[:] if len(dataset.txnameList) > 0]

        if slhadir:
            self.setSLHAdir(slhadir)

        import plottingFuncs ## propagate logging level!
        plottingFuncs.logger.setLevel ( logger.level )
        self.specialInits()

    def addToOfficialCurves ( self, curves : list,
            doTransformCoords : bool = False ) -> None:
        """ add the curves to .officialCurves or .expectedOfficialCurves """
        def addCurveTo ( addTo, curve, name ):
            for i,line in enumerate(addTo):
                cname = line["name"]
                if name in cname:
                    line = curve["points"]
                    if type(line)==dict:
                        # old format
                        for x,y in zip ( line["x"], line["y"] ):
                            addTo[i]["points"]["x"].append ( x )
                            addTo[i]["points"]["y"].append ( y )
                    else:
                        for segment in line:
                            for point in segment:
                                if doTransformCoords:
                                    point["y"]=point["x"]-point["y"]
                            addTo[i]["points"].append ( segment )

        for curve in curves:
            expected = "expE" in curve["name"]
            addTo = self.expectedOfficialCurves if expected else self.officialCurves
            exp = "exp" if expected else "obs"
            pm = ""
            if "P1" in curve["name"]:
                pm = "P1"
            if "M1" in curve["name"]:
                pm = "M1"
            name = f"{exp}Exclusion{pm}_"
            addCurveTo (  addTo, curve, name )

    def dictFromExpRes ( self, expRes : dict ) -> dict:
        """ given a SModelS expRes dictionary, create a
        first incomplete version of a validation dictionary """

        Dict = { 'signal': expRes['theory prediction (fb)'],
                 'UL': expRes['upper limit (fb)'],
                 'condition': expRes['maxcond'],
                 'dataset': expRes['DataSetID'] }
        if "nll_min" in expRes and "nll" in expRes:
            for i in [ "nll", "nll_SM", "nll_min", \
                       "nllA", "nllE", "nllEA", "eULpre", \
                       "eULpost", "r_nn_m1", "r_nn_p1", "r_expected_m1", \
                       "r_expected_p1", "mu_hat", "sigma_mu" ]:
                if i in expRes:
                    Dict[i]=expRes[i]
        if "StatModel" in expRes:
            Dict["StatModel"]=expRes["StatModel"]
        if "l_max" in expRes and "likelihood" in expRes:
            #Dict["llhd"]= round_to_n ( expRes["likelihood"], 4 )
            #Dict["lmax"]= round_to_n ( expRes["l_max"], 4 )
            #Dict['l_SM']= round_to_n ( expRes['l_SM'], 4 )
            nll = 900.
            if expRes["likelihood"]>0.:
                nll = round_to_n ( - np.log ( expRes["likelihood"] ), 4 )
            Dict["nll"]= nll
            nll_min = 900.
            if expRes["l_max"]>0.:
                nll_min = round_to_n ( - np.log ( expRes["l_max"] ), 4 )
            Dict["nll_min"]= nll_min
            nll_SM = 900.
            if expRes["l_SM"]>0.:
                nll_SM = round_to_n ( - np.log ( expRes['l_SM'] ), 4 )
            Dict['nll_SM']= nll_SM
        eul = expRes["expected upper limit (fb)"]
        oul = expRes["upper limit (fb)"]
        er = expRes["r_expected"]
        r = expRes["r"]
        if type(eul)==str:
            eul=eval(eul)
        if 'r_expected_p1' in expRes:
            er_p1 = expRes["r_expected_p1"]
            if type(er_p1)==str:
                er_p1=eval(er_p1)
            if er > 0.:
                Dict['eUL_m1']=round_to_n ( eul / er * er_p1, 5 )
        if 'r_expected_m1' in expRes:
            er_m1 = expRes["r_expected_m1"]
            if type(er_m1)==str:
                er_m1=eval(er_m1)
            if er > 0.:
                Dict['eUL_p1']=round_to_n ( eul / er * er_m1, 5 )
        if 'r_nn_p1' in expRes:
            r_p1 = expRes["r_nn_p1"]
            if type(r_p1)==str:
                r_p1=eval(r_p1)
            if r > 0.:
                Dict['UL_p1']=round_to_n ( oul / r * r_p1, 5 )
        if 'r_nn_m1' in expRes:
            er_m1 = expRes["r_nn_m1"]
            if type(er_m1)==str:
                er_p1=eval(er_m1)
            if r > 0.:
                Dict['UL_m1']=round_to_n ( oul / r * er_m1, 5 )
        if 'expected upper limit (fb)' in expRes:
            Dict['eUL']=expRes["expected upper limit (fb)"]
            drawExpected = self.options["drawExpected"]
            if drawExpected == "auto":
                drawExpected = True
            self.options["drawExpected"]=drawExpected
        if "efficiency" in expRes.keys():
            Dict["efficiency"] = round ( expRes['efficiency'], 8 )
        if 'best combination' in expRes.keys():
            Dict['best combination'] = expRes['best combination']
        return Dict


    def loadData(self, overwrite : bool = True ) -> int:
        """
        Tries to load an already existing python output.
        :param overwrite:  if True, then overwrite any existing data

        :returns: number of points added
        """

        validationDir = self.getValidationDir ( None )
        datafile = self.getDataFile(validationDir)
        if not os.path.isfile(datafile):
            if self.options["generateData"] == False:
                logger.error( f"Validation datafile {datafile} not found" )
            else:
                logger.info( f"Validation datafile {datafile} not found" )
            if overwrite:
                self.data = []
            return 0
        nprev = len(self.data)

        from validationHelpers import getValidationFileContent
        content = getValidationFileContent ( datafile )
        if overwrite:
            self.data = []
        # dict of current[!] validation content as values, slhafilename as keys
        slhadict = { x["slhafile"] : x for x in self.data }
        ctadded = 0
        # content["data"] is dict of previous[!] validation content
        for d in content["data"]:
            slhafile = d["slhafile"]
            # d here is one entry in the validation dict file
            if slhafile in slhadict:
                if not equal_dicts ( d, slhadict[slhafile], {"t",} ):
                    logger.error ( f"entry {d['slhafile']} changed content {d} != {slhadict[slhafile]}" )
                continue
            ctadded+=1
            self.data.append ( d )
        try:
            self.data.sort ( key = lambda x: x["axes"]["x"]*1e6 + x["axes"]["y"] )
        except:
            def getKey ( x ):
                if not "axes" in x or x["axes"] is None or not "x" in x["axes"]:
                    return -1e9
                return x["axes"]["x"]
            self.data.sort ( key = lambda x: getKey ( x ) )
        self.meta = content["meta"]
        if self.meta is None:
            self.meta = {}
        addedpoints = len(self.data)
        if not overwrite:
            logger.info ( f"merging old data with new: {nprev}+{len(content['data'])}={len(self.data)}" )
            self.meta["runs"]=f"{len(self.data)}"
        # self.data = content["data"]
        ndata = 0
        if self.data != None:
            ndata = len ( self.data )
        self.meta["npoints"] = ndata
        return addedpoints


    def getValidationDir ( self, validationDir : Optional[str] ) -> str:
        """ obtain the validation directory, usually,
            self.expRes.path + "/validation" """
        def mkdir ( mydir ):
            if not os.path.isdir(mydir):
                logger.info( f"Creating validation folder {mydir}")
                os.mkdir(mydir)
        if validationDir:
            mkdir ( validationDir )
            return validationDir
        validationFolder = "validation"
        if "validationFolder" in self.options:
            validationFolder = self.options["validationFolder"]
        validationDir = os.path.join(self.expRes.path,validationFolder)
        mkdir ( validationDir )
        return validationDir

    def setSLHAdir(self,slhadir : str ) -> None:
        """
        Defines the folder or .tar.gz file containing all the slha files to be
        used to generate the validation plot

        :param slhadir: existing folder containing SLHA files
        """

        if not os.path.isdir(slhadir) and not os.path.isfile(slhadir):
            logger.error( f"SLHA files not found in {slhadir} for {str(self)}" )
            sys.exit()
        else:
            self.slhaDir = slhadir

    def topologyHasWidths ( self ) -> bool:
        """ is this a topology with a width-dependency? """
        return "(" in self.axes

    def getOfficialCurves(self, get_all : bool = True,
            expected : bool = False,
            txname : Optional[str] = None,
            axes : Optional[str] = None ) -> Union[Dict,List]:
        """
        Reads the root file associated to the ExpRes and
        obtain the experimental exclusion curve for the corresponding TxName and
        Axes.
        :param get_all: get also the +- 1 sigma curves
        :param expected: if true, get expected instead of observed
        :param txname: if not None, then get curves for sth other than self.txName

        :return: a container of root TGraph objects
        """
        if txname is None:
            txname = self.txName
        if axes is None:
            axes = self.axes
        tgraphDict = getExclusionCurvesFor(self.expRes,txname=txname,
                       axes=axes, get_all = get_all, expected=expected )
        if not tgraphDict:
            return []
        tgraph = tgraphDict[txname]
        if len(tgraph)==0:
            return tgraph
        if get_all:
            return tgraph
        else:
            return [ tgraph[0] ]

    def getPlotFileName(self,validationDir : str, fformat : str = 'pdf') -> str:
        """
        Defines the name of the plot file and returns it

        :param validationDir: Folder where the plots and validation dictionaries
        will be saved
        :return: name of the plot file
        """

        if fformat.startswith("."):
            fformat = fformat[1:]

        filename = f"{self.expRes.globalInfo.id}_{self.txName}_"
        filename += self.niceAxes.replace(",","").replace("(","").replace(")","").\
                    replace("/","d")
        if self.combine:
            filename += '_combined'
        filename += f".{fformat}"

        filename = filename.replace(f"{self.expRes.globalInfo.id}_","")
        filename = os.path.join(validationDir,filename)
        filename = filename.replace("*","")
        ## render integer-valued masses as integers, e.g. '695.0' -> '695'
        filename = intifyAxesTitle ( filename )
        filename = filename.replace("._","_")
        return filename

    def getSLHAdir(self) -> str:
        """
        Returns path to the folders containing the SLHA files.
        If slhadir is a .tar.gz file, returns a temporary folder where the files
        have been extracted to.

        :return: path to the folder containing the SLHA files
        """

        if os.path.isdir(self.slhaDir):
            self.currentSLHADir = self.slhaDir
            return self.slhaDir
        elif os.path.isfile(self.slhaDir):
            try:
                tar = tarfile.open(self.slhaDir,'r:gz')
                nfiles = 0
                tempdir = "?"
                if "tempdir" in self.options and self.options["tempdir"]!=None:
                    tdir =  self.options["tempdir"]
                    if "/" in tdir or "." in tdir:
                        logger.warning ( f"you supplied {tdir} as a tempdir, I have been expecting a name without a '/' or a '.', you have been warned" )
                    tempdir = os.path.join ( os.getcwd(), tdir )
                    nfiles = len(glob.glob(f"{tempdir}/T*slha")) + 2
                else:
                    tempdir = tempfile.mkdtemp(dir=os.getcwd())
                p1 = tempdir.rfind("/")
                stempdir = tempdir[p1+1:]
                logger.info ( f"tempdir: {GREEN}{stempdir}{RESET}" )
                members=tar.getmembers()
                nmembers = len(members)
                # logger.debug ( f"nfiles {nfiles} nmembers {nmembers}" )
                if nfiles >= nmembers:
                    logger.debug ( f"the slha files seem to already be there, returning {tempdir}" )
                    self.currentSLHADir = tempdir
                    self.pointsInTarFile = nmembers-2
                    return tempdir
                if nfiles > 3:
                    logger.warning ( f"we have {nfiles} files, should have {nmembers}. Lets explode the tarball!" )
                countm = 0
                for m in members:
                    if m.name.endswith ( ".slha" ):
                        countm += 1
                self.pointsInTarFile = countm
                random.shuffle ( members )
                #if self.limitPoints != None and self.limitPoints > 0:
                #    members=members[:self.limitPoints]
                tar.extractall(path=tempdir,members=members)
                tar.close()
                logger.debug(f"SLHA files extracted to {tempdir}" )
                self.currentSLHADir = tempdir
                commentfile = f"{tempdir}/comment"
                with open ( commentfile, "wt" ) as f:
                    d = { "npoints": countm }
                    f.write ( f"{str(d)}\n" )
                return tempdir
            except Exception as e:
                logger.error(f"Could not extract SLHA files from {self.slhaDir}: {e}")
                sys.exit()
        else:
            logger.error(f"{self.slhaDir} is not a file nor a folder" )
            sys.exit()


    def getPrettyPlot(self,silentMode : bool = True ) -> None:
        """
        Uses the data in self.data and the official exclusion curve
        in self.officialCurves to generate a pretty exclusion plot
        :param silentMode: If True the plot will not be shown on the screen
        """
        if self.isOneDimensional():
            self.pretty = False
            return
        from prettyMatplotlib import createPrettyPlot
        options = copy.deepcopy ( self.options )
        if options["drawExpected"] == "auto":
            options["drawExpected"] = True

        self.plot, self.base = createPrettyPlot(self,silentMode=silentMode,
                   looseness = 1.2, options = options )
        self.pretty = True

    def savefig ( self, filename : str, add_logo : bool = False ) -> None:
        """ save the figure, never mind if root or matplotlib """
        dpi = 300
        y_offset = 0 ## the logo is bottom-anchored by default
        self.pprint ( f"saving to {YELLOW}{filename}{RESET}" )
        if hasattr ( self.plot, "Print" ):
            self.plot.Print(filename)
        if hasattr ( self.plot, "savefig" ):
            from smodels_utils.helper.various import pngMetaInfo
            metadata = pngMetaInfo()
            self.plot.savefig(filename,metadata=metadata , dpi = dpi )
        # Matplotlib 1D plots can draw the logo inside the axes (when enabled).
        if getattr ( self.plot, "_smodels_logo_inside", False ):
            return
        if add_logo:
            from addLogoToPlots import addLogo
            addLogo ( filename, dpi = dpi, y_offset = y_offset )

    def savePlot( self,validationDir : Union[None,str] = None,
                  fformat : str = 'png' ) -> bool:
        """
        Saves the plot in the format specified in the validationDir folder.
        If the folder does not exist, it will be created.
        If the folder is not defined the plot will be created in the
        analysis/validation/ folder

        :param validationDir: Folder where the plot will be saved
        :param fformat: File fformat (accepted by ROOT), i.e. pdf, png, jpg...
        """

        if not hasattr(self,'plot') or not self.plot:
            logger.warning("No plot found. Nothing will be saved")
            return False

        if hasattr ( self.plot, "dontplot" ) and self.plot.dontplot == True:
            logger.warning("Plotting got inhibited." )
            return False

        vDir = self.getValidationDir ( validationDir )

        filename = self.getPlotFileName(vDir,fformat)

        if self.pretty:
            #Print pdf, png and root formats
            filename = filename.replace(f".{fformat}",f"_pretty.{fformat}")
            logger.info ( f"saving to {YELLOW}{filename}{RESET}" )
            self.savefig ( filename, add_logo = True )
            newfilename = filename.replace(f".{fformat}",'.pdf')
            if self.options["pdfPlots"]:
               cmd = f"convert {filename} {newfilename}"
               import subprocess
               subprocess.getoutput ( cmd )
        else:
            add_logo = bool ( self.options.get ( "addLogo", False ) )
            self.savefig(filename, add_logo = add_logo )
            if fformat != "png":
                filename = filename.replace(f".{fformat}",'.png')
                try:
                    self.savefig(filename, add_logo = add_logo )
                except Exception:
                    # if fails because of missing dep, then just proceed
                    pass
        self.show ( filename )

        return True


    def getUglyPlot(self,silentMode : bool = True ) -> None:
        """
        Uses the data in self.data and the official exclusion curve
        in self.officialCurves to generate the exclusion plot
        :param silentMode: If True the plot will not be shown on the screen
        """

        if self.isOneDimensional():
            from oneDPlot import create1DPlot as createUglyPlot
        else:
            from uglyMatplotlib import createUglyPlot
        self.plot, self.base = createUglyPlot( self,silentMode=silentMode,
                                          options = self.options )
        self.pretty = False


    def isOneDimensional ( self ) -> Optional[bool]:
        """ are the data one-dimensional """
        if "forceOneD" in self.options and self.options["forceOneD"]:
            # we force 1d plotting mode
            return True
        if self.data in [ [], None ]:
            return None
        ys = []
        deltas_xy = []
        for ctPoints,pt in enumerate(self.data):
            if pt == None:
                continue
            if "axes" in pt and pt["axes"] != None and "x" in pt["axes"]:
                if not "y" in pt["axes"]:
                    #is1D = True
                    return True
                yvalue = pt["axes"]["y"]
                xvalue = pt["axes"]["x"]
                delta_xy = abs(yvalue - xvalue)/(yvalue+xvalue)
                deltas_xy.append ( delta_xy )
                if yvalue == "stable":
                    yvalue = 1e-26
                if type(yvalue) not in [ str ]:
                    ys.append ( yvalue )
        if sum ( deltas_xy ) < 1e-5:
            ## looks like y values are all equal to x values
            return True
        if len(ys)>0:
            deltay = max(ys)-min(ys)
            if deltay < 1e-17:
               logger.warning ( f"the range in y values {deltay} is quite small. let me make it a 1d plot!" )
               return True
        return False


    def toPdf ( self, validationDir : Optional[str] = None ) -> None:
        """ convert from png to pdf (new, for uproot) """
        vDir = self.getValidationDir ( validationDir )
        oldfilename = self.getPlotFileName(vDir,"png")
        if self.pretty:
            oldfilename = oldfilename.replace('.png','_pretty.png')
        newfilename = oldfilename.replace(".png",".pdf")
        command = f"convert {oldfilename} {newfilename}"
        import subprocess
        subprocess.getoutput ( command )

    def resultExistsAlready(self,slhafilename : str ) -> bool:
        """ does a result exist already for the given slha file """
        resultfile = f"{self.currentSLHADir}/results/{slhafilename}.py"
        if os.path.exists ( resultfile ):
            return True
        return False

    def runSModelS ( self, outputformat : int = 3 ) -> list:
        """ run SModelS proper
        :param outputformat: define if the output is v2 or v3
        :returns: list of slha files that we ran over
        """
        self.getSLHAdir()  #Path to the folder containing the SLHA files
        logger.debug( f"SLHA files for validation at {self.currentSLHADir}" )

        #Get list of input files to be tested
        try:
            fileList, inDir = modelTester.getAllInputFiles(self.currentSLHADir)
        except Exception: ## old version?
            fileList = modelTester.getAllInputFiles(self.currentSLHADir)
            inDir = self.slhaDir

        #Set temporary outputdir:
        outputDir = os.path.join ( self.currentSLHADir, "results" )
        if os.path.exists ( outputDir ):
            if self.options["generateData"] == None:
                logger.info ( "results folder exists already, and generateData is ondemand, so will use them" )
            else:
                if self.options["generateData"]==True:
                    logger.warning ( f"weird, {outputDir} already exists, and generateData is {self.options['generateData']}? Removing {outputDir}!" )
                    shutil.rmtree ( outputDir )
                    os.mkdir ( outputDir )
                else:
                    outputDir = tempfile.mkdtemp(dir=self.currentSLHADir,prefix='results_')
                    logger.warning ( f"weird, {outputDir} already exists, and generateData is {self.options['generateData']}? Creating new results folder {outputDir}" )
        else:
            os.mkdir ( outputDir )

        if self.options["generateData"]==None:
            self.loadData()
            tmp = []
            countSkipped = 0
            countSLHAFileInData = 0
            countResultExists = 0
            for f in fileList:
                if f.endswith ( ".tar.gz" ):
                    continue
                if f in [ "results", "coordinates", "comment", "recipe", "recipe.py" ]:
                    continue
                bf = os.path.basename ( f )
                if self.slhafileInData ( bf ):
                    countSkipped += 1
                    countSLHAFileInData += 1
                elif self.resultExistsAlready ( bf ):
                    self.addResultToData ( bf, f"{outputDir}/{bf}.py" )
                    countSkipped += 1
                    countResultExists += 1
                else:
                    tmp.append ( f )

            if countSkipped > 0:
                logger.info ( f"skipped a total of {countSkipped} points that are in temporary folder: generateData was set to 'ondemand'." )
                logger.info ( f" -> {countSLHAFileInData} points are already in final validation dictionary, for {countResultExists} points a file exists in {self.currentSLHADir}" )
                # lets randomize in these cases, so we can somewhat parallelize
                # FIXME it would be better if we locked individual slha files
            import random
            random.shuffle ( tmp )
            fileList = tmp
        else:
            self.data = []

        self.outputDir = outputDir

        parameterFile = self.getParameterFile(tempdir=outputDir,outputformat=outputformat)
        logger.info( f"SLHA dir {self.slhaDir}" )
        logger.info( f"Parameter file: {parameterFile}" )

        #Read and check parameter file, exit parameterFile does not exist
        parser = modelTester.getParameters(parameterFile)

        """ Test all input points """
        timeOut = 5000
        if "timeOut" in self.options:
            timeOut = self.options["timeOut"]
        self.willRun = self.addToListOfRunningFiles ( fileList )
        phandler = ProgressBarHandler()
        nmax = None
        if "limitPoints" in self.options and self.options["limitPoints"]>0:
            nmax = self.options["limitPoints"]
        if self.options["show"]:
            phandler.startProgressBar (
                dirs = [ self.outputDir.replace("/results","") ], nmax = nmax )
        modelTester.testPoints( self.willRun, inDir, outputDir, parser, self.db,
                               timeOut, False, parameterFile )
        self.removeFromListOfRunningFiles ( )
        phandler.killProgressBar()
        return fileList

    def getDataFromPlanes ( self ) -> Optional[bool]:
        """ run SModelS on the SLHA files from self.slhaDir and store the
        relevant data in self.data.

        The only difference between the v2 and v3 validation plots is the
        output format used by SModelS, which subclasses specify via their
        ``outputFormat`` class attribute.
        """
        #Get list of SLHA files:
        if not self.slhaDir:
            logger.warning("SLHA folder not defined")
            return False

        # first, run SModelS
        fileList = self.runSModelS ( outputformat = self.outputFormat )

        #Define original plot
        if self.massPlane == None:
            logger.error ( "no mass plane!" )
            return False

        #Now read the output and collect the necessary data
        self.ct_nooutput = 0
        for slhafile in fileList: # slhafiles:
            if "recipe" in slhafile:
                continue
            if "coordinates" in slhafile:
                continue
            if "comment" in slhafile:
                continue
            if not os.path.isfile(os.path.join(self.currentSLHADir,slhafile)):  #Exclude the results folder
                continue
            fout = os.path.join(self.outputDir,f"{slhafile}.py")
            self.addResultToData ( slhafile, fout )

        self._finalizeDataFromPlanes()

    def _readResultsFile ( self, fout : str ) -> Optional[dict]:
        """ read and execute one SModelS python output file.

        :param fout: path of the SModelS python output file
        :return: the smodelsOutput dictionary, or None if the file could
                 not be read or parsed
        """
        logger.debug ( f"reading {fout}" )
        with open(fout,'rt') as ff:
            txt = ff.read()
        cmd = txt.replace('\n','') # .replace("inf,","float('inf'),")
        myglobals = {}
        myglobals["inf"]=float("inf")
        myglobals["nan"]=float("nan")
        try:
            exec( cmd, myglobals )
        except SyntaxError as e:
            logger.error ( f"when reading {fout}: {e}. will skip" )
            try:
                os.unlink ( fout )
            except FileNotFoundError:
                pass
            return None
        return myglobals.get ( "smodelsOutput" )

    def selectResults ( self, res : list ) -> list:
        """ hook to select the relevant result(s) from the SModelS output.

        The default keeps all results. The v3 (graph) validation plot
        overrides this to pick the entry belonging to the current txname
        when it is unambiguous.
        """
        return res

    def txNameMatches ( self, expRes : dict ) -> bool:
        """ hook: does expRes describe exactly our txname? """
        return self.txName == expRes['TxNames'][0] and len(expRes['TxNames']) == 1

    def getMassesAndWidthsForPlane ( self, expRes : dict,
            slhafile : str ) -> tuple:
        """ hook: mass and width vectors to be run through the mass plane.

        The default (v2) uses the (rounded) masses from the SModelS output,
        falling back to the SLHA file name if no masses are available.
        """
        mass = expRes['Mass (GeV)']
        width = expRes.get("Width (GeV)")
        if mass is None or "TGQ12" in slhafile:
            ## FIXME, for TGQ12 why cant i use exptres?
            mass = self.getMassesFromSLHAFileName ( slhafile )
        return mass, width

    def handleMissingMasses ( self, slhafile : str ) -> bool:
        """ no masses are available in the SModelS output. Try to get the
        axes from the SLHA file name and store a failed point.

        :returns: True if a point was added to self.data
        """
        axes = self.getXYFromSLHAFileName ( slhafile, asDict = True )
        if axes == None or len(axes) == 0:
            return False
        D = { "slhafile": slhafile, "error": "no result",
              "axes": axes, "comment": "masses are None" }
        self.data.append ( D )
        return True

    def getEfficiencyParameters ( self, mass : list, width : list,
            expRes : dict ) -> list:
        """ hook: parameter list expected by the efficiency map lookup.

        The default (v2) is the flattened mass/width vector.
        """
        return self.getMassesAndWidths ( mass, width )

    def addResultToData ( self, slhafile : str, resultsfile : str ) -> Optional[int]:
        """ read one SModelS python result file and add it to self.data.

        This is the common implementation for the v2 (validationObjs) and
        v3 (graphsValidationObjs) validation plots. Subclasses customise it
        via the hooks selectResults, txNameMatches,
        getMassesAndWidthsForPlane, getVarsDict and getEfficiencyParameters.

        :param slhafile: name of the SLHA input file
        :param resultsfile: path of the SModelS python output file
        :return: 1 on success, 0 if the point was dropped, None if no
                 output file was found
        """
        fout = resultsfile
        if not os.path.isfile(fout):
            if self.ct_nooutput>4:
                ## suppress subsequently same error messages
                return
            logger.info( f"No SModelS output found for {slhafile} (should be {fout})" )
            self.ct_nooutput+=1
            if self.ct_nooutput==5:
                logger.info("did not find SModelS output 5 times subsequently. Will quench error msgs from now on.")
            return
        smodelsOutput = self._readResultsFile ( fout )
        if smodelsOutput is None:
            return 0
        if not 'ExptRes' in smodelsOutput:
            ## still get the masses from the slhafile name
            axes = self.getXYFromSLHAFileName ( slhafile, asDict = True )
            self.addDictionaryForFailedPoint ( smodelsOutput, axes )
            return 1
        dt = None
        if "OutputStatus" in smodelsOutput and "time spent" in smodelsOutput["OutputStatus"]:
            dt = smodelsOutput["OutputStatus"]["time spent"]
        res = self.selectResults ( smodelsOutput['ExptRes'] )
        expRes = res[0]
        #Double checks (to make sure SModelS ran as expected):
        leadingDSes = {}
        if len(res) != 1:
            logger.debug("Wait. We have multiple dataset Ids. Lets see if there is a combined result." )
            found_combined=False
            for eR in res:
                if eR == None:
                    continue
                datasetId = eR.get("DataSetID")
                if datasetId != None and  "combined" in datasetId:
                    logger.debug ( "found a combined result. will use it." )
                    found_combined=True
                    expRes = eR
            if self.options["keepTopNSRs"] not in [ None, 0 ]:
                maxR, expRes = -1., None
                for eR in res:
                    if eR == None or not "r_expected" in eR:
                        continue
                    r = eR["r_expected"]
                    while r in leadingDSes: # make sure it's unique
                        r = r * .9999
                    leadingDSes[r]=eR["DataSetID"]
                    if r>maxR:
                        maxR = eR["r_expected"]
                        expRes = eR
            if not found_combined and self.options["keepTopNSRs"] in [ None, 0 ]:
                logger.warning("We have multiple dataset ids, but none is a combined one. Skipping this point." )
                return 0
        if expRes == None:
            return 0
        if expRes['AnalysisID'] != self.expRes.globalInfo.id:
            logger.error( f"Something went wrong. Obtained results for the wrong analyses: {expRes['AnalysisID']}!={self.expRes.globalInfo.id}")
            return 0
        if not self.txNameMatches ( expRes ):
            logger.error( f"Something went wrong. Obtained results for the wrong txname: got {expRes['TxNames']} but want {self.txName}")
            return 0

        mass, width = self.getMassesAndWidthsForPlane ( expRes, slhafile )
        if mass is None:
            ## no masses available; try the SLHA file name
            if self.handleMissingMasses ( slhafile ):
                return 1
            return 0
        varsDict = self.getVarsDict ( mass, width, expRes, slhafile )
        if varsDict in [ None, {} ]:
            logger.debug( f"dropping {slhafile}, doesnt fall into the plane of {self.massPlane}." )
            return 0
        if type(dt) == str:
            if dt.endswith("s"):
                dt=dt[:-1]
            dt=float(dt)
        Dict = self.dictFromExpRes ( expRes )
        Dict['slhafile']=slhafile
        Dict['axes']=varsDict
        if type(dt)==float:
            Dict["t[s]"]=round(dt,3) ## in seconds
        if len(leadingDSes)>self.leadingDSThreshold:
            s = []
            n = self.options["keepTopNSRs"]
            for k,v in sorted ( leadingDSes.items(), reverse=True )[:n]:
                s.append ( (k,v) )
            Dict["leadingDSes"]= s
        if expRes['dataType'] == 'efficiencyMap':
            #Select the correct dataset (best SR):
            dataset = [dset for dset in self.expRes.datasets if dset.dataInfo.dataId == expRes['DataSetID']]
            if len(dataset)==1:
                dataset = dataset[0]
            else: ## probably the combined case. we take any dataset.
                dataset = self.expRes.datasets[0]

            txname = [tx for tx in dataset.txnameList if tx.txName == expRes['TxNames'][0]][0]
            if not "efficiency" in Dict.keys():
                total = self.getEfficiencyParameters ( mass, width, expRes )
                try:
                    eff = txname.txnameData.getValueFor(total)
                    if eff != None:
                        Dict['efficiency'] = round ( eff, 8 )
                except (SModelSError,ValueError) as e:
                    logger.error ( f"could not handle {slhafile}: {e} ({type(e)}) massGeV={total}" )
                    Dict=None
        logger.debug(f'expres keys : {expRes.keys()}')
        if Dict:
            self.data.append(Dict)
            return 1
        return 0

    def _finalizeDataFromPlanes ( self ) -> None:
        """ common tail of the getDataFromPlanes implementations.

        Remove the temporary SLHA folder (unless the user asked to keep it),
        warn if no data was found, and apply the k-factor to the theory
        predictions.
        """
        if self.currentSLHADir != self.slhaDir and not self.keep:
            logger.info ( f"now removing {self.currentSLHADir}" )
            shutil.rmtree ( self.currentSLHADir )

        if self.data == []:
            logger.error ( f"There is no data for {self.expRes.globalInfo.id}/{self.txName}/{self.axes}.\n Are the SLHA files correct? Are the constraints correct?" )

        #Apply k-factors to theory prediction (default is 1)
        for ipt, pt in enumerate ( self.data ):
            if "error" in pt.keys():
                continue
            pt['signal'] *= self.kfactor
            self.data[ipt] = pt
            self.data[ipt]['kfactor'] = self.kfactor

    def pprint ( self, *args ) -> None:
        """ convenience """
        print ( "[validationObjsBase]", *args )

    def addDictionaryForFailedPoint ( self, smodelsOutput : dict, axes ) -> None:
        """ a point has failed, no "ExptRes" is in smodelsOutput.
        create the dict that describes the failure.
        :returns: empty dictionary if axes not in plane
        """
        slhafile = os.path.basename ( smodelsOutput["OutputStatus"]["input file"] )
        folder = os.path.dirname ( smodelsOutput["OutputStatus"]["input file"] )
        if axes == None or len(axes)==0:
            return

        complaints["NoResultsFor"]+=1
        if complaints["NoResultsFor"]<4:
            logger.info( f"No results for {slhafile}" )
        if complaints["NoResultsFor"]==4:
            logger.info( "(quenching more info msgs)" )

        Dict = { 'slhafile': slhafile, 'error': 'no result', 'axes': axes,
                 'comment': "no ExptRes in smodelsOutput" }
        if "OutputStatus" in smodelsOutput:
            if 'file status' in smodelsOutput["OutputStatus"]:
                Dict["file status"]=smodelsOutput["OutputStatus"]["file status"]
            if 'decomposition status' in smodelsOutput["OutputStatus"]:
                Dict["decomposition status"]=smodelsOutput["OutputStatus"]["decomposition status"]
            if "warnings" in smodelsOutput["OutputStatus"]:
                warning = smodelsOutput["OutputStatus"]["warnings"]
                warning = warning.replace( f"{folder}/", "" ).replace ( folder, "" )
                Dict["warnings"] = warning
        self.data.append ( Dict )

    def getWidthsFromSLHAFileName ( self, filename : str ) -> List:
        """ try to guess the width vector from the SLHA file name
        :returns: list of widths
        """
        tokens = filename.replace(".slha","").split("_")
        if not tokens[0].startswith ( "T" ):
            self.pprint ( f"why does token 0 not start with a T??? {tokens[0]}" )
            sys.exit(-1)
        widths = []
        for t in tokens[1:]:
            try:
                v = float(t)
                widths.append ( v )
            except ValueError:
                pass
        ret = []
        for m in widths:
            if m>0. and m<1e-10:
                ret.append ( m )
        return ret

    def slhafileInData ( self, slhafile : str ) -> bool:
        """ is slhafile already in the data? """
        for d in self.data:
            slhashort = os.path.basename ( slhafile )
            if d["slhafile"] in [ slhafile, slhashort ]:
                return True
        return False

    def getMassesFromSLHAFileName ( self, filename : str ) -> List:
        """ try to guess the mass vector from the SLHA file name """
        tokens = filename.replace(".slha","").split("_")
        if not tokens[0].startswith ( "T" ):
            self.pprint ( f"why does token 0 not start with a T??? {tokens[0]}" )
            sys.exit(-1)
        masses = []
        for t in tokens[1:]:
            try:
                v = float(t)
                masses.append ( v )
            except ValueError:
                pass
        for m in masses:
            if m>0. and m<1e-10:
                continue
                # self.pprint ( "it seems there are widths in the vector. make sure we use them correctly." )
                # sys.exit()
        n=int(len(masses)/2)
        if len(masses) % 2 != 0:
            if "THSCPM7" in filename:
                n+=1 # for THSCPM7 we have [M1,M2,(M3,W3)],[M1,(M3,W3) ]
                ## so all works out if we just slice at one after the half
            elif not "T3GQ" in filename and not "T5GQ" in filename and not "T2Disp" in filename:
                self.pprint ( f"mass vector {masses} is asymmetrical. dont know what to do" )
            # sys.exit(-1)
        ret = [ masses[:n], masses[n:] ]
        if "T5GQ" in filename:
            ret = [ masses[:n+1], masses[n+1:] ]
        if "T2Disp" in filename:
            ret = [ masses[:2], masses[:2] ]
        return ret

    def getParameterFile(self,tempdir : str = None,
           outputformat : int = 3 ) -> str:
        """
        Creates a temporary parameter file to be passed to runSModelS

        :param tempdir: Temporary folder where the parameter file will be created.
        Default = current folder.
        :param outputformat: is it v2 or v3 type output?

        :returns: name of temporary parameter file
        """

        #Get the analysis ID, txname and dataset ID:
        expId = self.expRes.globalInfo.id
        txname = self.expRes.getTxNames()[0].txName

        #Get number of cpus:
        if not hasattr(self, 'ncpus') or not self.ncpus:
            self.ncpus  = 1
            if "ncpus" in self.options:
                self.ncpus = self.options["ncpus"]

        if tempdir is None: tempdir = os.getcwd()
        parFile = os.path.join ( tempdir, "parameter.ini" )
        if os.path.exists ( parFile ):
            if self.options['generateData']==None:
                logger.warning ( f"parameter file {parFile} exists already, but generateData is ondemand. Will use." )
            else:
                logger.warning ( f"weird, parameter file {parFile} already exists?" )
                parFile = tempfile.mktemp(dir=tempdir,prefix='parameter_',suffix='.ini' ) # , text=True )
        combine = "False"
        if self.combine:
            combine = "True"
            self.validationType="combine"
        model = self.options["model"]
        if model == "default":
            model = getDefaultModel ( tempdir )
        with open ( parFile, "w" ) as f:
            f.write("[options]\ninputType = SLHA\ncheckInput = True\ndoInvisible = True\ndoCompress = True\ncomputeStatistics = True\ntestCoverage = False\n" )
            f.write ( f"combineSRs = {combine}\n" )
            # f.write ( f"pyhfbackend = pytorch\n" )
            if self.options["keepTopNSRs"] not in  [ None, 0 ]:
                f.write ( "reportAllSRs = True\n" )
            sigmacut = 0.000000001
            minmassgap = 2.0
            minmassgapISR = 1.0
            maxcond = 1.0
            promptWidth=1.1
            if "sigmacut" in self.options:
                sigmacut = self.options["sigmacut"]
            if "minmassgap" in self.options:
                minmassgap = self.options["minmassgap"]
            if "minmassgapISR" in self.options:
                minmassgapISR = self.options["minmassgapISR"]
            if "maxcond" in self.options:
                maxcond = self.options["maxcond"]
            if "promptWidth" in self.options:
                promptWidth = self.options["promptWidth"]
            dataselector = "all"
            if len(self.expRes.datasets)>1:
                dataselector = "efficiencyMap"
            useTevatron = False
            if "useTevatronCLsConstruction" in self.options:
                useTevatron = self.options["useTevatronCLsConstruction"]
            asimovIsExpected = False
            if "asimovIsExpected" in self.options:
                asimovIsExpected = self.options["asimovIsExpected"]
            if asimovIsExpected or useTevatron:
                f.write("[experimentalFeatures]\n" )
            if useTevatron:
                f.write ( f"tevatroncls = {useTevatron}\n" )
            if asimovIsExpected:
                f.write ( f"asimovisexpected = {asimovIsExpected}\n" )
            f.write(f"[parameters]\nsigmacut = {sigmacut}\nminmassgap = {minmassgap}\n")
            f.write(f"minmassgapISR = {minmassgapISR}\nmaxcond = {maxcond}\nncpus = {self.ncpus}\n" )
            f.write(f"[database]\npath = {self.databasePath}\nanalyses = {expId}\ntxnames = {txname}\ndataselector = {dataselector}\n" )
            f.write(f"[printer]\noutputFormat = version{outputformat}\noutputType = python\n")
            f.write("[particles]\n")
            if not "share.models" in model and not model.endswith(".slha") and not "/" in model:
                model = f"share.models.{model}"
            f.write(f"model={model}\n" )
            f.write(f"promptWidth={promptWidth}\n" )
            expected = self.options["expectationType"]
            f.write( f"[python-printer]\naddElementList = False\ntypeOfExpectedValues={expected}\nprintTimeSpent=True\naddStatModel=True\n")
            if self.options["errorsForR"]:
                f.write ( f"errorsForR={self.options['errorsForR']}\n" )
            if outputformat == 3:
                f.write ( "addNodesMap=True\n" )
            moreNLLs = False
            if "moreNLLs" in self.options:
                moreNLLs = self.options["moreNLLs"]
            if moreNLLs:
                import extendedPythonPrinter
        return parFile

    def getTxname ( self ) -> Optional[object]:
        """ obtain the correct sms/axes/data maps, i.e. the ones corresponding to
        our txname """
        ds = self.expRes.datasets[0]
        ## FIXME need to search
        for txn in ds.txnameList:
            if txn.txName == self.txName:
                return txn
        return None

    def removeFromListOfRunningFiles ( self ) -> None:
        """ remove files listed in fileList to list of running  files """
        fileList = self.willRun
        current = {}
        if os.path.exists ( self.runningDictFile ):
            with open ( self.runningDictFile, "rt" ) as f:
                try:
                    current = eval ( f.read() )
                except Exception as e:
                    logger.info ( f"exception {e}" )
        for f in fileList:
            if f.endswith ( ".tar.gz" ):
                continue
            if f in [ "results", "coordinates", "comment" ]:
                continue
            try:
                current.pop ( f )
            except KeyError: # it's not in, so nothing to take out
                # we can ignore
                pass
        self.lockFile()
        with open ( self.runningDictFile, "wt" ) as f:
            from smodels_utils.helper.various import py_dumps
            d = py_dumps(current)
            f.write ( f"{d}\n" )
        self.unlockFile()
        self.willRun = []
        return


    def addToListOfRunningFiles ( self, fileList : List ) -> List:
        """ add files listed in fileList to list of running  files
        :returns: list you should actually run
        """
        current = {}
        shouldRun = set()
        if os.path.exists ( self.runningDictFile ):
            with open ( self.runningDictFile, "rt" ) as f:
                try:
                    current = eval ( f.read() )
                except Exception as e:
                    logger.info ( f"exception {e}" )
        cleanedcurrent = {}
        for f,t in current.items():
            dt = ( time.time() - t ) / 60. # minutes
            ## FIXME we should actually only take out once
            ## we run out of "good" points
            if dt < 15.: # after 15 minutes we take it out!
                cleanedcurrent[f]=t
        current = cleanedcurrent
        for f in fileList:
            if f.endswith ( ".tar.gz" ):
                continue
            if f in [ "results", "coordinates", "comment" ]:
                continue
            if not f in current:
                if self.limitPoints in [-1, None] or len(shouldRun)<self.limitPoints:
                    current[f]=time.time()
                    shouldRun.add ( f )
        self.lockFile()
        with open ( self.runningDictFile, "wt" ) as f:
            from smodels_utils.helper.various import py_dumps
            d = py_dumps(current)
            f.write ( f"{d}\n" )
        self.unlockFile()
        return shouldRun


    def lockFile ( self, lockfile : Union [ None, str ] = None ) -> None:
        """ a locking mechanism """
        if lockfile is None:
            lockfile = self.runningDictLockFile
        ctr = 0
        while os.path.exists ( lockfile ):
            ctr+=1
            time.sleep ( .1 * ctr )
            if ctr > 10: # we dont wait forever
                self.unlockFile( lockfile )
                return
        from pathlib import Path
        Path ( lockfile ).touch()

    def unlockFile( self, lockfile : Union [ None, str ] = None ) -> None:
        """ a locking mechanism """
        if lockfile is None:
            lockfile = self.runningDictLockFile
        if os.path.exists ( lockfile ):
            try:
                os.unlink ( lockfile )
            except FileNotFoundError:
                pass

    def getAverageTime ( self ) -> float:
        """ compute the average t spent per point.
        we average only over points with results
        :returns: average time, in seconds
        """
        tot, n = 0., 0
        for d in self.data:
            if not "t[s]" in d:
                continue
            tot += d["t[s]"]
            n += 1
        if n == 0:
            return 0.
        return round ( tot / n, 3 )

    def saveData(self,validationDir : Union[None,os.PathLike] =None,
                 datafile : Union[None,os.PathLike] =None) -> bool:
        """
        Saves the data and plot in a text file in the validationDir folder.
        If the folder does not exist, it will be created.
        If the folder is not defined the plot will be created in the
        analysis/validation/ folder
        If datafile is not define, uses the default naming (Txname_axes.py)

        :param validationDir: Folder where the root file will be saved
        :param datafile: Name of the data file

        :returns: true, if all worked fine
        """

        if not hasattr(self,'data') or not self.data:
            logger.warning("No data found." ) # Nothing will be saved")
            return False ## dont return false, as we might need to update meta

        if self.options["generateData"] in [ None, "ondemand" ]:
            nadded = self.loadData ( overwrite = False )
            logger.info ( f"loaded {len(self.data)} data points" )
            if nadded == 0:
                logger.warning("No additional points." ) #  Nothing will be saved")
                # return False # dont return false we might need to update meta

        validationDir = self.getValidationDir ( validationDir )

        if not datafile:
            datafile = self.getDataFile(validationDir)
        self.datafile = datafile
        lockfile = f"{datafile}.lock"
        self.lockFile ( lockfile )
        self.pprint ( f"saving {len(self.data)} points to {datafile}" )
        #Save data to file
        f = open(datafile,'w')
        # make sure that axes dictionaries are sorted lexicographically by key
        for point in self.data:
            if not isinstance ( point, dict ):
                continue
            axes = point.get("axes")
            if isinstance ( axes, dict ):
                ## render integer-valued masses as integers, e.g. 695.0 -> 695
                point["axes"] = sortAxesKeys ( intifyAxesValues ( axes ) )
            elif isinstance ( axes, list ):
                point["axes"] = intifyAxesValues ( axes )
        dataStr = streamlineValidationData ( self.data )
        f.write(f"validationData = {dataStr}\n")
        from smodels import installation
        from smodels_utils import SModelSUtils
        nerr = 0
        for i in self.data:
            if "error" in i:
                nerr += 1
        dt = round ( ( time.time() - self.t0 ) / 60. / 60., 3 ) ## in hours
        #hostname = "unknown"
        import socket
        hostname = socket.gethostname()
        axes = self.axes
        if type(axes ) == str:
            try:
                axes = eval ( axes )
            except Exception:
                pass
        axes = sortAxesKeys ( axes )
        meta = { "smodelsver": installation.version(), "axes": axes,
                 "npoints": len(self.data), "nerr": nerr, "dt[h]": dt,
                 "expectationType": self.options["expectationType"],
                 "utilsver": SModelSUtils.version(), "timestamp": time.asctime() }
        if getAxisType ( axes ) == "v2":
            meta["axes_v2"]=axes
            meta["axes"]=axisV2ToV3 ( axes )
        if "style" in self.options:
            meta["style"]=self.options["style"]
        if os.path.isfile ( self.slhaDir ):
            ## currently we have sha1sums only for named tarballs
            meta["sha1for"] = os.path.basename ( self.slhaDir )
            meta["sha1"]=sha1sum ( self.slhaDir )
        if hasattr ( self.expRes.globalInfo, "includeCRs" ):
            meta["includeCRs"]=self.expRes.globalInfo.includeCRs
        if hasattr ( self.expRes.datasets[0].dataInfo, "thirdMoment" ):
            meta["thirdMoments"]=True
        if os.path.exists ( f"{validationDir}/../validation_commentary.txt" ):
            with open( f"{validationDir}/../validation_commentary.txt","rt") as f2:
                txt=f2.read().strip()
                meta["commentary"]=txt
        if hasattr ( self.expRes.globalInfo, "resultType" ):
            meta["resultType"]=self.expRes.globalInfo.resultType
        meta["signalUncertainty"] = getattr ( self.expRes.globalInfo,
                                              "signalUncertainty", None )
        if hasattr ( self, "getDataMap" ): # V3
            dm = self.getDataMap()
            dmn = {}
            for k,v in dm.items():
                unit = str(v[2])
                if unit == "1.00E+00 [GeV]":
                    unit = "GeV"
                if unit == "1.00E+00 [MeV]":
                    unit = "MeV"
                vn = ( v[0], v[1], unit )
                dmn[k]=vn
            meta["dataMap"] = dmn
        from smodels.base import runtime
        if type(runtime._experimental)==dict and "spey" in runtime._experimental and \
                runtime._experimental["spey"]==True:
            if self.expRes.datasets[0].dataInfo.dataId != None:
                import spey
                meta["spey"]=spey.__version__
        if hasattr ( self, "pointsInTarFile" ):
            meta["nmax"]=self.pointsInTarFile
        meta["host"]=hostname
        meta["nSRs"]=len ( self.expRes.datasets )
        meta["avg_t[s]"]=self.getAverageTime()
        if not hasattr ( self, "meta" ):
            self.meta = {}
        if "runs" in self.meta:
            meta["runs"] = self.meta["runs"]
        if 'dt[h]' in self.meta:
            dt = round ( dt + self.meta["dt[h]"], 3 )
            meta["dt[h]"] = dt
        if not "runs" in meta:
            meta["runs"]=f"{len(self.data)}"
        if hasattr ( self, "ncpus" ):
            meta["ncpus"]=self.ncpus
        if self.namedTarball != None:
            nT = self.namedTarball
            if type(nT) == list:
                for i,t in enumerate(nT):
                    nT[i]=t.strip()
            meta["namedTarball"]=nT
        meta["tarball"]=self.slhaDir[self.slhaDir.rfind("/")+1:]
        useTevatronCLs = False
        asimovIsExpected = False
        try:
            from smodels.base.runtime import experimentalFeature
            useTevatronCLs = experimentalFeature ( "tevatroncls" )
            asimovIsExpected = experimentalFeature ( "asimovisexpected" )
        except Exception:
            self.pprint ( "experimentalFeature not yet available. its ok we can skip this" )
        if useTevatronCLs:
            meta["tevatroncls"]= useTevatronCLs
        if asimovIsExpected:
            meta["asimovisexpected"]= asimovIsExpected
        from smodels_utils.helper.various import py_dumps
        comments = { "dt[h]": "wall clock time in hours",
                     "avg_t[s]": "time spent per point with result in seconds" }
        ds = py_dumps ( meta, indent=4, double_quotes = True, comments = comments )
        f.write( f"meta = {ds}\n" )
        f.close()
        self.unlockFile ( lockfile )

        return True

    def show ( self, filename : str ) -> None:
        """ we were asked to also show <filename> """
        # term = os.environ["TERM"]
        if not self.options["show"]: #  or not term == "xterm-kitty":
            return
        showPlot ( filename )

    def getNiceAxes(self,axesStr : str) -> str:
        """
        Convert the axes definition format ('[[x,y],[x,y]]')
        to a nicer format ('Eq(MassA,x)_Eq(MassB,y)_Eq(MassA,x)_Eq(MassB,y)')

        :param axesStr: string defining axes in the old format

        :return: string with a nicer representation of the axes (more suitable for printing)
        """
        from validationHelpers import getAxisType, axisV2ToV3, getNiceAxes
        if getAxisType ( axesStr ) == "v2":
            return getNiceAxes ( axisV2ToV3 ( axesStr ) )
        return self.massPlane.getNiceAxes ( axesStr )

    def computeWeight ( self, point ) -> float:
        """ compute the weight of a point by computing the area of its
        voronoi cell """
        if 0.<point[1]<1e-6:
            point[1]=rescaleWidth( point[1] )
        for i,hull in enumerate(self.hulls):
            if point_in_hull ( point, hull ):
                return self.volumes[i]
        return self.average_area


    def computeAgreementFactor ( self, looseness : float =1.2,
            signal_factor : float =1.0, weighted : bool = False ) -> float:
        """ computes how much the plot agrees with the official exclusion curve
        by counting the points that are inside/outside the official
        exclusion curve, and comparing against the points' r values
        ( upper limit / predict theory cross section )
        :param looseness: how much do we loosen the criterion? I.e. by what factor do we
               change the cross sections in favor of getting the right assignment?
        :param signal_factor: an additional factor that is multiplied with
               the signal cross section,
        :param weighted: weight the points with the areas of their Voronoi cells

        :returns: agreement factor
        """
        #import ROOT
        curve = self.getOfficialCurves( get_all = False, expected = False )
        if curve == []:
            logger.error( f"could not get official tgraph curve for {self.expRes.globalInfo.id} {self.txName} {self.axes}" )
            return 1.0
        curve = curve[0]
        if isinstance(curve,list):
            for c in curve:
                objName = c.GetName()
                if 'exclusion_' in objName:
                    curve = c
                    break

        from smodels_utils.helper.rootTools import completeROOTGraph
        completeROOTGraph ( curve )

        pts= { "total": 0, "excluded_inside": 0, "excluded_outside": 0,
               "not_excluded_inside": 0, "not_excluded_outside": 0, "wrong" : 0 }

        self.computeHulls()

        for point in self.data:
            if "error" in point.keys():
                continue
            x,y=None, None
            try: ## we seem to have two different ways of writing the x,y values
                x=point["axes"]['x']
                y=point["axes"]['y']
            except Exception:
                pass
            try:
                x,y=point["axes"][0],point["axes"][1]
            except Exception:
                pass
            if x == None or y == None:
                continue
            w = 1.
            if weighted:
                w = self.computeWeight ( [x,y] )
            if y==0: y=1.5 ## to avoid points sitting on the line
            if point["UL"]==None:
                continue
            excluded = point["UL"] < point["signal"]
            really_excluded = looseness * point["UL"] < point["signal"] * signal_factor
            really_not_excluded = point["UL"] > looseness * point["signal"] * signal_factor
            from smodels_utils.helper.rootTools import exclusionCurveToTGraph
            rcurve = exclusionCurveToTGraph ( curve )
            inside = rcurve.IsInside ( x, y )
            pts["total"]+=w
            s=""
            if excluded:
                s="excluded"
            else:
                s="not_excluded"
            if inside:
                s+="_inside"
            else:
                s+="_outside"
            pts[s]+=w
            if really_excluded and not inside:
                pts["wrong"]+=w
            if really_not_excluded and inside:
                pts["wrong"]+=w
        if pts["total"]==0:
            return float("nan")
        return 1.0 - float(pts["wrong"]) / float(pts["total"])

    def computeHulls ( self ) -> None:
        """ compute the convex hulls from the Voronoi
            partition, so we can later weight points with the areas of the
            Voronoi cell """
        if not self.options["weightedAgreementFactor"]: #  self.weightedAF:
            return
        # we could weight the point with the area of its voronoi partition
        points = []
        for point in self.data:
            try: ## we seem to have two different ways of writing the x,y values
                x,y=point["axes"]['x'],point["axes"]['y']
            except Exception:
                x,y=point["axes"][0],point["axes"][1]
            points.append ( [x,y] )
        xy=np.array ( points )
        if max ( xy[::,1] ) < 1e-6:
            points = [ [ x,rescaleWidth(y) ] for x,y in points ]

        from scipy.spatial import Voronoi, ConvexHull
        vor = Voronoi ( points )
        ## FIXME now get the bounding box of a point, then
        ## get the area of the bounding box. weight the points with that area.
        # now check for [ 1700. -15. ]
        self.hulls = []
        self.volumes = []
        totalarea = 0.
        n_points = 0
        for i, reg_num in enumerate(vor.point_region):
            indices = vor.regions[reg_num]
            if not (-1 in indices): # s me regions can be opened
                hull = ConvexHull(vor.vertices[indices])
                n_points += 1
                self.hulls.append ( hull )
                vol = hull.volume
                self.volumes.append ( vol )
                totalarea += vol
        self.average_area = totalarea / n_points


    def getDataFile(self,validationDir : str,fformat : str ='pdf') -> str:
        """
        Defines the name of the .py file and returns it

        :param validationDir: Folder where the root file will be saved

        :return: name of the .py file
        """
        if fformat.startswith("."):
            fformat = fformat[1:]
        datafile = self.getPlotFileName(validationDir,fformat)
        datafile = datafile.rstrip(fformat)
        if not datafile.endswith ( "." ):
            datafile += "."
        return f"{datafile}py"
