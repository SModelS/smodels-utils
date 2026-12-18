#!/usr/bin/env python3

""" simple script to create smodels-database.json that will be used
to mark SModelS entries at hepdata """

import os, sys
from typing import Union
from smodels_utils.helper.databaseManipulations import filterFastLimFromList,\
         filterSupersededFromList
from smodels_utils.helper.terminalcolors import *
from smodels.experiment.expResultObj import ExpResult

class HepJsonCreator:
    def __init__ ( self, long_version : bool, dbpath : os.PathLike ):
        """
        :ivar extra_fields: if false, then add only fields required by hepdata,
        :param long_version: create the long, now default version,
        not the old short version
        if true, add more info like wiki page url, arxiv id, publication, etc
        """
        ## the short version is this super simplistic version that
        ## hepdata was using initially
        self.long_version = long_version
        self.extra_fields = True
        if not os.path.exists ( "cache" ):
            os.mkdir ( "cache" )
        self.entries = {}

        from smodels.experiment.databaseObj import Database
        dbpaths = dbpath.split("+")
        validNames = [ "official", "superseded", "fastlim", "full_llhds",
            "nonaggregated", "backup", "latest", "backupunittest",
            "unittest", "debug" ]
        for dbp in dbpaths:
            dbp = dbp.strip()
            if not os.path.exists ( dbp ):
               if not dbp in validNames:
                   print ( f"[createHepJson] {dbpath} not found" )
                   sys.exit()
        self.dbpath = dbpath
        self.db = Database ( dbpath )

    def merge ( self, entry1, entry2, anaId ):
        """ merge two entries """
        for k,v in entry2.items():
            if not k in entry1:
                entry1[k]=v
                continue
            if k == "resultType": #  and v != entry1[k]:
                #if v in entry1[k]: ## already in!
                #    continue
                entry1[k]+=f",{v}"
                continue
            if k == "path" and v != entry1[k]:
                if v in entry1[k].split(","): ## already in!
                    continue
                entry1[k]+=f",{v}"
                continue
            if k == "SRcomb":
                if v in [ None, "None" ]: ## skip
                    continue
                entry1[k] = v
                # print ( f"merging {entry1} and {entry2}: {entry1}" )
                continue
            if k == "prettyName":
                # take the shorter!
                if v in entry1[k]:
                    entry1[k]=v
            if str(v) != str(entry1[k]):
                print ( f"[createHepJson] {YELLOW}entry '{k}' differs between ul and em for {anaId}: '{v}' != '{entry1[k]}'{RESET}" )
                print ( f"[createHepJson] {YELLOW}will use {entry1[k]}{RESET}" )
        entry1["merged"]=True
        return entry1

    def getHepData ( self, nr : int, ana_id : str ) -> str:
        """ get either the content of https://www.hepdata.net/record/ins{nr}, if evaluable,
        or get this url, FIXME not used """
        hepdata = f"https://www.hepdata.net/record/ins{nr}"
        cachefile = f"cache/{nr}"
        if os.path.exists ( cachefile ):
            try:
                with open ( cachefile, "rt" )  as f:
                    content = f.read()
                    f.close()
                    return content
            except Exception as e:
                print ( f"{RED}cannot read cachefile '{cachefile}': '{e}'{RESET}" )
        import requests
        req = requests.request ( url=hepdata, method="GET" )
        try:
            content = eval(req.content)
            ret = content["@id"]
            with open ( cachefile, "wt" ) as f:
                f.write ( ret )
                f.close()
            return ret
        except SyntaxError as e:
            print ( f"{RED}cannot read content for #{nr}[{ana_id}]:: {hepdata}: {str(req.content)[:80]} {e}{RESET}" )
            return hepdata

    def short_header ( self ):
        self.f.write ( "{\n" )

    def header( self ):
        """ header of the json file """
        import smodels
        self.f.write ( "{\n" )
        self.f.write ( '  "schema_version": "1.0.0",\n' )
        self.f.write ( '  "tool": "SModelS",\n' )
        # ver = smodels.installation.version()
        ver = self.db.databaseVersion
        self.f.write (f'  "version": "{ver}",\n' )
        from datetime import datetime
        from zoneinfo import ZoneInfo
        # now = datetime.now(timezone.utc)
        now = datetime.now(ZoneInfo("Europe/Vienna"))
        timestamp = now.isoformat()
        self.f.write (f'  "date_created": "{timestamp}",\n' )
        self.f.write (f'  "implementations_description": "SModelS analysis",\n' )
        self.f.write ( '  "link_types": [ "main_url", "val_url", "publication", "arXiv" ],\n' )
        self.f.write ( '  "url_templates": {\n' )
        self.f.write ( '    "main_url": "https://github.com/SModelS/smodels-database-release/tree/main/{path}",\n' )
        self.f.write ( '    "val_url": "https://smodels.github.io/docs/Validation#{name}",\n' )
        if self.extra_fields:
            self.f.write ( '    "publication": "https://doi.org/{publication_doi}",\n' )
            self.f.write ( '    "arXiv": "https://arxiv.org/abs/{arXiv_id}"\n' )
        self.f.write ( '  },\n' )
        self.f.write ( '  "analyses" : [\n' )

    def short_footer ( self ):
        self.f.write ( '\n}\n' )

    def footer(self):
        """ footer of the json file """
        self.f.write ( '  ],\n' )
        self.f.write ( '  "implementations_license": {\n' )
        self.f.write ( '      "name": "cc-by-4.0",\n' )
        self.f.write ( '      "url": "https://creativecommons.org/licenses/by/4.0"\n' )
        self.f.write ( '  }\n' )
        self.f.write ( '}\n' )

    def getInspireFromWebPage ( self, gI ) -> Union[None,int]:
        """ try to get the inspire number from the wiki page """
        # print ( f"@@X1 getInspireFromWebPage {gI.id} {gI.url}" )
        if not hasattr ( gI, "url" ):
            return None
        import requests
        url = gI.url
        if "ATLAS" in gI.id and not url.endswith ( "index.php" ):
            if url.endswith ( "/") :
                url += "index.php"
            else:
                url += "/index.php"
        try:
            r = requests.get ( url, timeout=300 )
        except Exception as e:
            print ( f"[createHepJson] not getting inspire id for {gI.id} from {url}: {e}. skipping!" )
            return None
        txt = r.text
        ## first search for inspirehep.net/record links
        p1 = txt.find("://inspirehep.net/record/")
        while p1 > 0 and len(txt)>0:
            p1 = txt.find("://inspirehep.net/record/")
            txt = txt[p1+25:]
            p2 = txt.find('"')
            tmp = txt[:p2]
            if tmp.endswith("/"):
                tmp = tmp[:-1]
            if len(tmp)>0 and not "_INSPIRE_ID" in tmp and not "cord</a>" in tmp:
                try:
                    tmp = int(tmp)
                    return tmp
                except ValueError as e:
                    print ( f"[createHepJson] ValueError(1) {e}: {tmp}" )
                    pass
        p1 = txt.find("://inspirehep.net/literature/")
        # print ( f"@@X3 p1B {p1}" )
        while p1 > 0 and len(txt)>0:
            p1 = txt.find("://inspirehep.net/literature/")
            txt = txt[p1+29:]
            p2 = txt.find('"')
            tmp = txt[:p2]
            #print ( f"@@X4 tmp {tmp}" )
            try:
                tmp = int(tmp)
                return tmp
            except ValueError as e:
                print ( f"[createHepJson] ValueError(2) {e}: {tmp}" )
        txt = r.text
        ## now try  hepdata.net/record links
        p1 = txt.find("://www.hepdata.net/record/ins")
        while p1 > 0 and len(txt)>0:
            p1 = txt.find("://www.hepdata.net/record/ins")
            txt = txt[p1+29:]
            p2 = txt.find('"')
            tmp = txt[:p2]
            if len(tmp)>0 and not "_HEPDATA_" in tmp and not "d</a>" in tmp:
                try:
                    tmp = int(tmp)
                    return tmp
                except ValueError as e:
                    print ( f"[createHepJson] ValueError(3) {e}: {tmp}" )
                    # print ( e )
        return None

    def getAnaId ( self, descr : str ) -> str:
        """ for e.g. ATLAS-SUSY-2018-05-ewk get ATLAS-SUSY-2018-05 """
        extensions = [ "-ma5", "-ewk", "-strong", "-agg", "-hino", "-multibin", \
                       "-exclusive" ]
        for ext in extensions:
           descr = descr.replace(ext,"")
        return descr

    def sortSRcombs ( self, srcombs ) -> list:
        """ sort the SR combinations in the order: onnx, pyhf, slv2, slv1,
        other sl variants, roofit; unknown ones go last """
        order = { "onnx": 0, "pyhf": 1, "slv2": 2, "slv1": 3, "roofit": 5 }
        def keyFunc ( x : str ):
            xL = x.lower()
            if xL in order:
                return ( order[xL], x )
            if xL.startswith ( "sl" ):
                return ( 4, x )  ## other SL variants
            return ( 6, x )
        return sorted ( srcombs, key = keyFunc )

    def collectEntry ( self, i : int, er : ExpResult ) -> dict:
        """ collect a single entry, return the dictionary
        :param i: entry #
        :param n_entries: number of entries, total

        :returns: the dictionary
        """
        gI = er.globalInfo
        from smodels_utils.helper.various import getCollaboration
        coll = getCollaboration ( gI.id )
        dses = er.datasets
        resultType = "EM"
        allSRcombs = er.typeOfStatsModel ( regionSetName = None, specifySL = True )
        SRcomb = ", ".join ( self.sortSRcombs ( allSRcombs ) ) if allSRcombs != None else None
        if len(dses) == 1 and dses[0].dataInfo.dataId == None:
            resultType = "UL"
        Id = self.getAnaId ( gI.id )
        entry = { "exp": coll, "ana_id": Id, "resultType": resultType }
        path = gI.path.replace("/globalInfo.txt","")
        p1 = path.rfind("/")
        entry["path"]=path[p1+1:]
        if hasattr ( gI, "type" ):
            entry["signature_type"]=gI.type
        for ds in dses:
            #if hasattr ( ds.dataInfo, "thirdMoment" ):
            #    SRcomb = "SLv2"
            for txn in ds.txnameList:
                if not hasattr ( txn, "dataUrl" ):
                    continue
                dU = txn.dataUrl
                if dU == None:
                    continue
                if "/ins" in dU:
                    p1 = dU.find("/ins")
                    tmp = dU[p1+4:]
                    p2 = tmp.find("/")
                    if p2 > -1 :
                        tmp = tmp[:p2]
                    p2 = tmp.find("?")
                    if p2 > -1 :
                        tmp = tmp[:p2]
                    p2 = tmp.find("_")
                    if p2 > -1 :
                        tmp = tmp[:p2]
                    # print ( "tmp", dU, "->", tmp )
                    inspire = tmp
                    #hepdata = self.getHepData  ( inspire, Id )
                    # inspire = f"https://inspirehep.net/literature/{tmp}"
                    #entry["hepdata"]=hepdata
                    entry["inspire"]=inspire
                    break
        if SRcomb != None:
            entry["SRcomb"]=SRcomb
        if hasattr ( gI, "arxiv" ):
            ar = gI.arxiv
            p1 = ar.rfind("/")
            entry["arXiv_id"]=ar[p1+1:]
        if hasattr ( gI, "prettyName" ):
            entry["pretty_name"]=gI.prettyName
        if True and hasattr ( gI, "publication" ):
            entry["paper"]=gI.publication
        if hasattr ( gI, "publicationDOI" ):
            doi = gI.publicationDOI
            # doi = doi.replace("http://doi.org/","")
            doi = doi.replace("https://doi.org/","")
            entry["publication_doi"]=doi
        wiki = gI.url
        if ";" in wiki:
            wiki = wiki.find(";")
        entry["wiki"]=wiki
        if not "inspire" in entry:
            inspire = self.getInspireFromWebPage ( gI )
            if inspire != None:
                entry["inspire"]=inspire
                #hepdata = self.getHepData  ( inspire, Id )
                #entry["hepdata"]= hepdata
        if False:
            print ( f"[createHepJson] {entry}" )
        if False and Id == "ATLAS-SUSY-2019-04": #  and resultType == "EM":
            import sys, IPython; IPython.embed( colors = "neutral" )
        return entry

    def sort ( self, expResList : list ) -> list:
        """ sort the expResList, for now lexigraphically """
        #ret = [ x for x in expResList ]
        #return ret
        label_d = {}
        for er in expResList:
            dsId = "em"
            if er.datasets[0].dataInfo.dataId == None:
                dsId = "ul"
            l = f"{er.globalInfo.id}_{dsId}"
            if l in label_d.keys():
                print ( f"[createHepJson] {RED}{l} already in {list(label_d.keys())}{RESET}" )
            label_d[l]=er
        labels = list ( label_d.keys() )
        labels.sort()
        ret = [ label_d[l] for l in labels ]
        print ( f"[createHepJson] sorting {len(expResList)} -> {len(ret)}" )
        return ret

    def removeYieldsOnly ( self, expResList : list ) -> list:
        """ remove all expRes that only have yields, no txnames """
        ret = []
        for eR in expResList:
            hasTxnames = False
            for ds in eR.datasets:
                if len (ds.txnameList)>0:
                    hasTxnames = True
                    break
            if hasTxnames:
                ret.append ( eR )
        return ret

    def collectEntries( self, expResList ) ->  bool:
        """ collect entries into self.entries """
        n_results = len(expResList)
        for i,er in enumerate(self.sort(self.removeYieldsOnly(expResList))):
            dsId = "em"
            if er.datasets[0].dataInfo.dataId == None:
                dsId = "ul"
            print ( f"[createHepJson] {GREEN}{i+1}/{n_results}: {er.globalInfo.id}:{dsId}{RESET}" )
            entry = self.collectEntry ( i, er )
            Id = self.getAnaId ( er.globalInfo.id )
            if Id in self.entries: #  and not "merged" in self.entries[Id]:
                merged = self.merge ( self.entries[Id], entry, Id )
                self.entries[Id] = merged
            else:
                self.entries[Id] = entry
        return True

    def short_body( self ):
        expResList = self.db.getExpResults()
        expResList = filterFastLimFromList ( expResList )
        supersededList = filterSupersededFromList ( expResList, True )
        superseded = set ( [ x.globalInfo.id for x in supersededList ] )
        self.collectEntries ( expResList )
        from smodels_utils.helper.various import getSqrts
        first = True
        ver = self.db.databaseVersion
        dotlessver = ver.replace(".","")
        baseUrl = f"https://smodels.github.io/docs/ListOfAnalyses#"
        supersededUrl = f"https://smodels.github.io/docs/ListOfAnalysesWithSuperseded#"
        # baseUrl = f"https://smodels.github.io/docs/ListOfAnalyses{dotlessver}#"
        # baseUrl = f"https://smodels.github.io/docs/ListOfAnalyses{dotlessver}WithSuperseded#"
        for anaId,entry in self.entries.items():
            if not "inspire" in entry:
                continue
            if not first:
                self.f.write ( ',\n' )
            inspire = entry["inspire"]
            self.f.write ( f'      "{inspire}": [\n' )

            resultTypes = entry["resultType"].lower().split(",")
            validations = set()
            for resultType in resultTypes:
                if anaId in superseded:
                    validations.add ( f'"{supersededUrl}{anaId}"' )
                else:
                    validations.add ( f'"{baseUrl}{anaId}"' )
                #validations.append ( f'"{baseUrl}{anaId}_{resultType}"' )
            for i,validation in enumerate(validations):
                self.f.write ( f'              {validation}' )
                isLast = ( i == len(validations)-1 )
                if not isLast:
                    self.f.write ( ',' )
                self.f.write ( '\n' )
            self.f.write ( "\n      ]" )
            first = False

    def body( self ):
        """ the body of the json file, i.e. the actual list of entries """
        expResList = self.db.getExpResults()
        expResList = filterFastLimFromList ( expResList )
        self.collectEntries ( expResList )
        from smodels_utils.helper.various import getSqrts
        first = True
        def writeLabel ( label : str, entry : list, isFirst : bool ):
            """ from entry, write 'label' """
            if not label in entry:
                return
            if not isFirst:
                self.f.write ( ',\n' )
            l = entry[label]
            self.f.write ( f'      "{label}": "{l}"' )

        for anaId,entry in self.entries.items():
            if not "inspire" in entry:
                col = RED
                if "PAS" in anaId or "CONF" in anaId:
                    col = YELLOW
                print ( f"[createHepJson] {col}no inspire id for {anaId}: skip!{RESET}" )
                continue
            if not first:
                self.f.write ( ',\n' )
            first = False
            self.f.write ( '    {\n' )
            inspire = entry["inspire"]
            self.f.write ( f'      "inspire_id": {inspire},\n' )

            labels = []
            if self.extra_fields:
                labels = [ "ana_id" ]
            for label in labels:
                writeLabel ( label, entry, isFirst=True )
            self.f.write ( ',\n' )
            sqrts = getSqrts ( anaId )
            exp = entry["exp"]
            resultTypes = entry["resultType"].lower().split(",")
            implementations = []
            for path in entry["path"].split(","):
                implementation = f'{sqrts}TeV/{exp}/{path}/'
                implementations.append ( implementation )
            self.f.write ( f'      "implementations": [\n' )
            validations = []
            for resultType in resultTypes:
                validations.append ( f'{anaId}_{resultType}' )

            isFirst=True
            for implementation,validation in zip(implementations,validations):
                if not isFirst:
                    self.f.write ( ",\n" )
                self.f.write ( '        {\n' )
                self.f.write ( f'          "name": "{validation}",\n' )
                self.f.write ( f'          "path": "{implementation}"\n' )
                self.f.write ( '        }' )
                isFirst=False

            self.f.write ( f'\n      ],\n' )
            isFirst = True
            labels = [ "pretty_name", "signature_type" ]
            if self.extra_fields:
                labels = [ "pretty_name", "publication_doi", "arXiv_id", "SRcomb", "signature_type", "wiki" ]
            for label in labels:
                writeLabel ( label, entry, isFirst )
                isFirst = False
            self.f.write ( '\n    }' )
        self.f.write('\n' )

    def check ( self, analysisId : str ):
        """ check what entry we would get for a single analysis,
        for debugging """
        expResList = self.db.getExpResults( analysisIDs = [ analysisId ] )
        expResList = filterFastLimFromList ( expResList )
        for er in expResList:
            entry = self.collectEntry ( 0, er )
            print ( er )
            print ( entry )

    def create( self, outputfile : os.PathLike ):
        """ create smodels-analyses.json """
        self.f=open(outputfile,"wt")
        if self.long_version:
            self.header( )
            self.body( )
            self.footer()
        else:
            self.short_header( )
            self.short_body( )
            self.short_footer()
        print ( f"[createHepJson] writing to {outputfile}" )
        self.f.close()

    def uploadTarget ( self ) -> os.PathLike:
        """ the path of the file in the smodels.github.io repository
        we upload to """
        scriptdir = os.path.dirname ( os.path.abspath ( __file__ ) )
        return os.path.abspath ( os.path.join ( scriptdir, "..", "..",
            "smodels.github.io", "docs", "smodels-analyses.hepdata.json" ) )

    def complain ( self, msg : str ):
        """ complain loudly about something that did not work out """
        print ( f"[createHepJson] {RED}{'!'*70}" )
        print ( f"[createHepJson] !!! ERROR: {msg}" )
        print ( f"[createHepJson] {'!'*70}{RESET}" )

    def upload ( self, outputfile : os.PathLike, git_push : bool = False ) -> bool:
        """ upload the json file to the smodels.github.io repository,
        i.e. copy it to <repo>/docs/smodels-analyses.hepdata.json.
        complain loudly if it cannot be done.
        :param git_push: if true, also git-add, git-commit, git-push it in the repo
        :returns: True if the upload was successful
        """
        target = self.uploadTarget()
        targetdir = os.path.dirname ( target )
        problems = []
        if not os.path.exists ( outputfile ):
            problems.append ( f"cannot upload: output file '{outputfile}' does not exist" )
        if not os.path.isdir ( targetdir ):
            problems.append ( f"cannot upload: target directory '{targetdir}' does not exist" )
        if problems:
            for problem in problems:
                self.complain ( problem )
            return False
        import shutil
        shutil.copy ( outputfile, target )
        print ( f"[createHepJson] {GREEN}uploaded '{outputfile}' to '{target}'{RESET}" )
        if git_push:
            self.gitPush ( target )
        return True

    def gitPush ( self, target : os.PathLike ) -> bool:
        """ git-add, git-commit, git-push the uploaded file in the
        smodels.github.io repository
        :returns: True if the push was successful
        """
        import subprocess
        ## determine the repo root from the target file
        r = subprocess.run ( [ "git", "rev-parse", "--show-toplevel" ],
                cwd=os.path.dirname ( target ), capture_output=True, text=True )
        if r.returncode != 0:
            self.complain ( f"cannot git push: no git repository at '{os.path.dirname(target)}': {r.stderr.strip()}" )
            return False
        repodir = r.stdout.strip()
        relpath = os.path.relpath ( target, repodir )
        def runGit ( cmd : list ):
            return subprocess.run ( [ "git" ] + cmd, cwd=repodir,
                    capture_output=True, text=True )
        r = runGit ( [ "add", relpath ] )
        if r.returncode != 0:
            self.complain ( f"git add failed for '{relpath}': {r.stderr.strip()}" )
            return False
        print ( f"[createHepJson] git added '{relpath}' in '{repodir}'" )
        msg = f"update {relpath} (database {self.db.databaseVersion})"
        r = runGit ( [ "commit", "-m", msg ] )
        if r.returncode != 0:
            if "nothing to commit" in r.stdout + r.stderr:
                print ( f"[createHepJson] {YELLOW}nothing to commit for '{relpath}'{RESET}" )
            else:
                self.complain ( f"git commit failed: {(r.stdout + r.stderr).strip()}" )
                return False
        else:
            print ( f"[createHepJson] git commit '{msg}'" )
        r = runGit ( [ "push" ] )
        if r.returncode != 0:
            self.complain ( f"git push failed: {(r.stdout + r.stderr).strip()}" )
            return False
        print ( f"[createHepJson] {GREEN}pushed '{relpath}' in '{repodir}' to remote{RESET}" )
        return True

    def interact ( self ):
        """ start interactive shell, to debug """
        import IPython; IPython.embed( colors = "neutral" )

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(
        description="simple script to create the smodels-analyses.json files" )
    dbpath = os.path.abspath ( \
        f"{os.path.dirname(__file__)}/../../smodels-database" )
    ap.add_argument('-d', '--dbpath',
            help= f'path to database [{dbpath}]',
            default=dbpath)
    ap.add_argument('-o', '--outputfile',
            help='path to database [smodels-analyses.json]',
            default='smodels-analyses.json')
    ap.add_argument('-s', '--short_version',
            help='create short version, not long',
            action='store_true' )
    ap.add_argument('-c', '--check',
            help='check the entry of one analysis',
            type=str, default=None )
    ap.add_argument('-i', '--interact',
            help='launch interactive shell at the end',
            action='store_true' )
    ap.add_argument('-p', '--git_push',
            help='after upload, git-add, git-commit, git-push the file in the smodels.github.io repository',
            action='store_true' )
    args = ap.parse_args()
    args.long_version = not args.short_version
    # args.dbpath = "official"
    creator = HepJsonCreator( args.long_version, args.dbpath )
    if args.check not in [ "", None ]:
        creator.check ( args.check )
        import sys; sys.exit()
    creator.create( args.outputfile )
    creator.upload( args.outputfile, git_push = args.git_push )
    if args.interact:
        creator.interact()
