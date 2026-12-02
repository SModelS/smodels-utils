#!/usr/bin/env python3

import shutil, os, sys, time, shlex
from smodels.matching import modelTester
from smodels.experiment.databaseObj import Database
from pathlib import Path
from smodels_utils.helper.terminalcolors import PINK, RESET

# printers are self-registering
from stats_ml import yieldsPrinter, csvPrinter
from yields_helpers import outputFile, lock, unlock, normalizeMass

JOB_PRINT_LIMIT = 3
_jobPrints = []
_jobCount = 0
_skipCount = 0

def pprint ( *args, **kwargs ):
    """ pretty print, with the [slurm_yields] label in pink """
    print ( f"{PINK}[slurm_yields]{RESET}", *args, **kwargs )

def queueSkipPrint ( fn : str ):
    """ print only the first 'exists. skipping' message, count the rest """
    global _skipCount
    _skipCount += 1
    if _skipCount == 1:
        pprint ( f"{fn} exists. skipping" )

def queueJobPrint ( lines : list ):
    """ print the first few jobs immediately, queue the rest """
    global _jobCount
    _jobCount += 1
    if _jobCount <= JOB_PRINT_LIMIT:
        for line in lines:
            pprint ( line )
    else:
        _jobPrints.append ( lines )

def flushJobPrints ():
    """ print the last queued job, with an ellipsis if jobs were skipped """
    global _jobCount, _skipCount
    if _jobPrints:
        if len ( _jobPrints ) > 1:
            pprint ( "... (more submissions) ... " )
        for line in _jobPrints[-1]:
            pprint ( line )
        _jobPrints.clear()
    if _skipCount > 1:
        omitted = _skipCount - 1
        pprint ( f"... {omitted} more skipping message{'s' if omitted > 1 else ''} omitted" )
    _skipCount = 0
    _jobCount = 0

def logCall ( jobids : list ):
    logfile = f"slurm.log"
    #logfile = f"{os.environ['HOME']}/yields_creator.log"
    line = ""
    for i in sys.argv:
        if " " in i or "," in i:
            i = f'"{i}"'
        line += f"{i} "
    line = line.strip()
    lastline = ""
    if os.path.exists( logfile ):
        f=open(logfile,"rt")
        lines = f.readlines()
        f.close()
        if len(lines)>0:
            lastline = lines[-1].strip()
            p = lastline.find("]")
            lastline = lastline[p+2:]
    if line == lastline: # skip duplicates
        return
    jobid_logs = "slurm_jobids.log"
    # short version in logfile, long version with jobids in jobid_logs
    f=open(logfile,"at")
    g=open(jobid_logs,"at")
    f.write ( f"# slurm_yields.py-{time.asctime()}\n" )
    f.write ( f"{line}\n\n" )
    f.close()
    g.write ( f"# slurm_yields.py-{time.asctime()}\n" )
    g.write ( f"{line}\n" )
    s_jobids = ','.join(map(str,jobids))
    s_jobids = ""
    for i,jobid in enumerate(jobids):
        if i!=0:
            s_jobids += ", "
            if i % 6 == 0:
                s_jobids += "\n#         "
        s_jobids += str(jobid)
    g.write ( f"# jobids: {s_jobids}\n\n" )
    g.close()

def prepare( options ):
    Path ( "slha_scan/" ).mkdir(exist_ok=True)
    Path ( "slurm_logs/" ).mkdir(exist_ok=True)
    Path ( options["outputdir"] ).mkdir(exist_ok=True)

def cleanOldScripts ( maxAgeHours : float = 10. ):
    """ remove scripts in the submit folder that are older than maxAgeHours """
    submitdir = Path ( "submit" )
    if not submitdir.exists():
        return
    cutoff = time.time() - maxAgeHours * 3600
    for script in submitdir.glob ( "*.sh" ):
        try:
            if script.is_file() and script.stat().st_mtime < cutoff:
                script.unlink()
                pprint ( f"removed old script {script}" )
        except FileNotFoundError:
            pass

def cleanTempFiles ( outputdir : str ):
    """ remove all *.temp files in outputdir """
    tempdir = Path ( outputdir )
    if not tempdir.exists():
        return
    for tempfile in tempdir.glob ( "*.temp" ):
        try:
            if tempfile.is_file():
                tempfile.unlink()
                pprint ( f"removed temp file {tempfile}" )
        except FileNotFoundError:
            pass

def getPoints():
    points = []
    points.append ( { "mN2": 180,  "mC1": 180, "mN1": 157 } )
    points.append ( { "mN2": 405,  "mC1": 405, "mN1": 360 } )
    points.append ( { "mN2": 360,  "mC1": 360, "mN1": 285 } )
    points.append ( { "mN2": 105,  "mC1": 105, "mN1": 60 } )
    points.append ( { "mN2": 285,  "mC1": 285, "mN1": 240 } )
    points.append ( { "mN2": 150,  "mC1": 110, "mN1": 70 } )
    points.append ( { "mN2": 120,  "mC1": 150, "mN1": 100 } )
    # points.append ( { "mN2": 225,  "mC1": 225, "mN1": 211 } )
    return points

def submit ( mN2, mC1, mN1, options ):
    mN2 = normalizeMass ( mN2 )
    mC1 = normalizeMass ( mC1 )
    mN1 = normalizeMass ( mN1 )
    oFile = outputFile ( mN2, mC1, mN1, options )
    for ext in [ "err", "temp" ]:
        fn = f"{oFile}.{ext}"
        if os.path.exists ( fn ):
            queueSkipPrint ( fn )
            # import sys; sys.exit()
            return
        else:
            pass
            # pprint ( f"{fn} doesnt exist" )
    csvFile = f"{oFile}.csv"
    jsonFile = f"{oFile}.json"
    csvExists = os.path.exists ( csvFile )
    jsonExists = os.path.exists ( jsonFile )
    if csvExists and jsonExists:
        queueSkipPrint ( csvFile )
        return
    # a lone result file is incomplete: discard it and resubmit the point
    for fn, exists in [ ( csvFile, csvExists ), ( jsonFile, jsonExists ) ]:
        if exists:
            try:
                os.remove ( fn )
                pprint ( f"removed incomplete result {fn}" )
            except FileNotFoundError:
                pass
    for m in [ "mN1", "mC1", "mN2" ]:
        options.pop(m,None)
    txname = options['txname'][1:]
    if txname == "SlepSlep":
        txname = "Slep"
    jobname = f"{txname}{mN2}{mC1}_{mN1}"
    if mC1 == mN2:
        jobname = f"{txname}{mN2}_{mN1}"
    if options["enable_full"]:
        jobname = f"f{jobname}"
    if options.get ( "analysis" ):
        jobname = f"{options['analysis']}_{jobname}"
    # the command that the batch script will run
    # use the interpreter from the submission environment (often provided by modules)
    python_exe = sys.executable
    yields_cmd = [ python_exe, "./yieldsCreator.py" ]
    yields_cmd += [ "--mN1", f"{mN1}", "--mC1", f"{mC1}", "--mN2", f"{mN2}" ]
    yields_cmd += [ "--compute_xsecs" ]
    for option, value in options.items():
        if option in [ "grid", "all", "point", "txname", "analysis", "time", "spey_rootfit" ]:
            continue
        if type(value)==bool:
            if value == True:
                yields_cmd += [ f"--{option}" ]
            else:
                pass
#        elif type(value)!=str:
#            print ( f"[yieldsCreator] option {option} is {type(value)} {value}" )
        else:
            yields_cmd += [ f"--{option}", str(value) ]

    # create a small batch script with a unique name, overwriting any old one
    submitdir = Path ( "submit" )
    submitdir.mkdir ( exist_ok = True )
    jname = f"{txname}"
    if options.get ( "analysis" ):
        jname = f"{options['analysis']}_{txname}"
    script = submitdir / f"{jname}_mN2_{mN2}_mC1_{mC1}_mN1_{mN1}.sh"
    scriptcontent = "#!/bin/bash\n\n"

    scriptcontent += "# the script removes itself once the job has finished\n"
    scriptcontent += f"script={shlex.quote(os.path.abspath(script))}\n"
    scriptcontent += "# trap 'rm -f \"$script\"' EXIT\n\n"

    # a killed job must not leave a stale lock file behind
    tempFile = os.path.abspath ( f"{oFile}.temp" )
    killLog = os.path.abspath ( "slurm.kills" )
    scriptcontent += "# remove the lock on termination and log the incident\n"
    scriptcontent += f"tempfile={shlex.quote(tempFile)}\n"
    scriptcontent += f"killlog={shlex.quote(killLog)}\n"
    scriptcontent += "cleanup() {\n"
    scriptcontent += "    if [ -f \"$tempfile\" ]; then\n"
    scriptcontent += "        printf '%s | job=%s | signal=%s | removed %s\\n' \"$(date '+%F %T')\" \"${SLURM_JOB_ID:-none}\" \"$1\" \"$tempfile\" >> \"$killlog\"\n"
    scriptcontent += "        rm -f \"$tempfile\"\n"
    scriptcontent += "    fi\n"
    scriptcontent += "}\n"
    scriptcontent += "on_signal() { cleanup \"$1\"; exit 1; }\n"
    scriptcontent += "trap 'on_signal TERM' TERM\n"
    scriptcontent += "trap 'on_signal HUP' HUP\n"
    scriptcontent += "trap 'on_signal INT' INT\n"
    scriptcontent += "trap 'cleanup EXIT' EXIT\n\n"

    # run in the submission directory with the required environment
    scriptcontent += f"cd {shlex.quote(os.getcwd())}\n"

    # initialize lmod/modules if available and load the Python module used at submit time
    lmod_cmd = os.environ.get ( "LMOD_CMD" )
    if lmod_cmd:
        lmod_init = os.path.join ( os.path.dirname ( os.path.dirname ( lmod_cmd ) ), "init", "bash" )
        scriptcontent += f'[ -f {shlex.quote(lmod_init)} ] && source {shlex.quote(lmod_init)}\n'
    scriptcontent += 'if ! type module >/dev/null 2>&1; then\n'
    scriptcontent += '  for f in /etc/profile.d/z*lmod*.sh /etc/profile.d/*lmod*.sh /etc/profile.d/modules.sh; do\n'
    scriptcontent += '    [ -f "$f" ] && source "$f"\n'
    scriptcontent += '  done\n'
    scriptcontent += 'fi\n'

    py_module = None
    parts = Path ( python_exe ).parts
    for i, part in enumerate ( parts ):
        if part == "python" and i + 1 < len ( parts ):
            candidate = parts[i + 1]
            if candidate and candidate[0].isdigit():
                py_module = f"python/{candidate}"
                break
    if py_module is None:
        for mod in os.environ.get ( "LOADEDMODULES", "" ).split ( ":" ):
            if mod.lower().startswith ( "python/" ):
                py_module = mod
                break
    if py_module is not None:
        scriptcontent += f'module load {shlex.quote(py_module)} >/dev/null 2>&1 || true\n'

    # propagate key environment variables from the submission environment
    for var in ( "PYTHONPATH", "PATH", "LD_LIBRARY_PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL" ):
        val = os.environ.get ( var )
        if val:
            scriptcontent += f"export {var}={shlex.quote(val)}\n"

    # optionally activate the spey-roofit environment just before running the yields creator
    if options.get ( "spey_rootfit", False ):
        scriptcontent += "source ~/git/spey-roofit/spey_env\n"

    scriptcontent += " ".join ( shlex.quote(i) for i in yields_cmd ) + "\n"
    with open ( script, "wt" ) as f:
        f.write ( scriptcontent )
    os.chmod ( script, 0o755 )

    cmd = []
    if shutil.which ( "sbatch" ) != None:
        cmd = [ "sbatch", "--export=NIL", "-c", "6", "--time", str(options["time"]), "--mem", "2G" ]
        cmd += [ "--job-name", jobname ]
        #cmd = [ "sbatch", "-c", "2", "--time", "479" ]
        cmd += [ "--error", f"./slurm_logs/%j.out",
                 "--output", f"./slurm_logs/%j.out" ]
    cmd += [ str(script) ]
    joblines = [ f"{' '.join(cmd)}" ]
    if options["dry_run"]:
        for jobline in joblines:
            print ( f" - dry_run: {jobline}" )
        queueJobPrint ( joblines )
        return
    import subprocess
    lock ( oFile )
    a = subprocess.run ( cmd, stdout = subprocess.PIPE )
    joblines.append ( f'{a.stdout.strip().decode("utf-8")}' )
    queueJobPrint ( joblines )
    sjobid = str ( a.stdout.strip() ).split(" ")[-1]
    try:
        jobid = int ( sjobid.replace("'","") )
        return jobid
    except ValueError as e:
        pass
    return None

def runGrid( options : dict ) -> list:
    prepare ( options )
    rm_temp = bool ( options.pop ( "rm_temp", False ) )
    if rm_temp:
        cleanTempFiles ( options["outputdir"] )
    dmMothers = int ( options["dmMothers"] )
    dmN1 = int ( options["dmN1"] )
    minMothers = int ( options["minMothers"] )
    minN1 = int ( options["minN1"] )
    maxMothers = int ( options["maxMothers"] )
    maxN1 = int ( options["maxN1"] )
    max_dm = int ( options["max_dm"] )
    min_dm = int ( options["min_dm"] )
    halfway = bool ( options["halfway"] )
    for i in [ "dmMothers", "dmN1", "minMothers", "minN1", \
               "maxMothers", "maxN1", "max_dm", "min_dm", "halfway" ]:
        options.pop ( i )
    from smodels.matching import modelTester
    parser = modelTester.getParameters(options["inifile"])
    txname = parser["database"]["txnames"]
    options["txname"]=txname
    anaids = parser["database"]["analyses"].split(",")
    anaids = [ x.strip() for x in anaids ]
    options["analysis"] = anaids[0]
    jobids = []
    if not halfway:
        for mN2 in range(minMothers,maxMothers, dmMothers ):
            for mN1 in range ( minN1, maxN1, dmN1 ):
                if mN2 - mN1 < min_dm:
                    continue
                if mN2 - mN1 > max_dm:
                    continue
                jobid = submit ( mN2, mN2, mN1, options )
                if jobid != None:
                    jobids.append ( jobid )
    if halfway:
        for mN2 in range( minMothers, maxMothers, dmMothers ):
            for mN1 in range ( minN1, maxN1, dmN1 ):
                mC1 = normalizeMass ( (mN2 + mN1)/2. )
                if mC1 - mN1 < min_dm:
                    continue
                if mN2 - mN1 > max_dm:
                    continue
                jobid = submit ( mN2, mC1, mN1, options )
                if jobid != None:
                    jobids.append ( jobid )
    flushJobPrints()
    return jobids

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="create points for joaquin" )
    ap.add_argument( '--halfway',
            help='put mC1 halfway between mN2 and mN1', action='store_true')
    ap.add_argument( '--dry_run',
            help='just show the batch jobs', action='store_true')
    ap.add_argument( '--enable_full',
            help='enable full likelihoods', action='store_true')
    ap.add_argument( '--rm_temp',
            help='remove all *.temp files in outputdir before running',
            action='store_true')
    ap.add_argument( '--spey-rootfit',
            help='source ~/git/spey-roofit/spey_env in the batch scripts before running yieldsCreator.py',
            action='store_true')
    ap.add_argument( '--dmMothers',
            help='dm(mothers) for the grid [50]', type=int, default = 50 )
    ap.add_argument( '--minMothers',
            help='minimum mass of mothers for the grid [100]', type=int, default = 100 )
    ap.add_argument( '--maxMothers',
            help='maximum mass of mothers for the grid [401]', type=int, default = 401 )
    ap.add_argument( '--dmN1',
            help='dm(LSP) for the grid [30]', type=int, default = 30 )
    ap.add_argument( '--max_dm',
            help='max_dm between mothers and LSP [None]', type=int, default = int(1e6) )
    ap.add_argument( '--min_dm',
            help='min_dm between mothers and LSP [0]', type=int, default = 1 )
    ap.add_argument( '--minN1',
            help='minimum mass of LSP for the grid [0]', type=int, default = 0 )
    ap.add_argument( '--maxN1',
            help='maximum mass of LSP for the grid [300]', type=int, default = 300 )
    ap.add_argument( '--mN1',
            help='mass of N1', type=float, default = None )
    ap.add_argument( '--mC1',
            help='mass of C1', type=float, default = None )
    ap.add_argument( '--mN2',
            help='mass of N2', type=float, default = None )
    ap.add_argument( '--inifile',
            help='path to ini file [default.ini]', type=str, default = "default.ini" )
    ap.add_argument( '--outputdir',
            help='output directory [yields_results]',
            type=str, default = "yields_results" )
    ap.add_argument( '--time',
            help='job time limit in minutes [299]', type=int, default = 5*60-1 )
    args = ap.parse_args()

    jobids = runGrid( vars(args) )
    logCall(jobids)
    cleanOldScripts()
