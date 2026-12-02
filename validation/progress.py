#!/usr/bin/env python3

"""
.. module:: progress.py
   :synopsis: a progress report of all validation jobs

"""

import glob, time, sys, copy, os
from tqdm import tqdm
from typing import Dict, Union, Optional

# result files smaller than this (in bytes) are considered broken/erroneous
# and are counted as "nerr", everything else as "ngood"
MINSIZE = 900

RED = "\033[31m"
GREEN = "\033[32m"
RESET = "\033[0m"


class StackedTqdm ( tqdm ):
    """a tqdm bar with a red segment for all 'nerr' entries, followed
    horizontally by a green segment for all 'ngood' entries."""

    def __init__ ( self, *args, nerr : int = 0, ngood : int = 0, **kwargs ):
        self.nerr = nerr
        self.ngood = ngood
        super().__init__ ( *args, **kwargs )

    @property
    def format_dict ( self ):
        d = super().format_dict
        d["nerr"] = self.nerr
        d["ngood"] = self.ngood
        return d

    @staticmethod
    def format_meter ( n, total, elapsed, ncols=None, prefix='', ascii=False,
                       unit='it', unit_scale=False, rate=None, bar_format=None,
                       postfix=None, unit_divisor=1000, initial=0, colour=None,
                       nerr=0, ngood=0, **extra_kwargs ):
        """render the stacked red/green bar. mostly mirrors tqdm's own
        format_meter, but with two colour segments instead of one."""
        if total and n >= (total + 0.5):  # allow float imprecision
            total = None

        elapsed_str = tqdm.format_interval ( elapsed )
        if rate is None and elapsed:
            rate = (n - initial) / elapsed
        inv_rate = 1 / rate if rate else None
        format_sizeof = tqdm.format_sizeof
        rate_noinv_fmt = ((format_sizeof(rate) if unit_scale else f'{rate:5.2f}')
                          if rate else '?') + unit + '/s'
        rate_inv_fmt = ((format_sizeof(inv_rate) if unit_scale else f'{inv_rate:5.2f}')
                        if inv_rate else '?') + 's/' + unit
        rate_fmt = rate_inv_fmt if inv_rate and inv_rate > 1 else rate_noinv_fmt

        if unit_scale:
            n_fmt = format_sizeof ( n, divisor=unit_divisor )
            total_fmt = format_sizeof ( total, divisor=unit_divisor ) if total is not None else '?'
        else:
            n_fmt = str ( n )
            total_fmt = str ( total ) if total is not None else '?'

        try:
            postfix = ', ' + postfix if postfix else ''
        except TypeError:
            pass

        remaining = ( total - n ) / rate if rate and total else 0
        remaining_str = tqdm.format_interval ( remaining ) if rate else '?'
        percentage = ( n / total * 100 ) if total else 0

        l_bar = f"{prefix}: " if prefix else ""
        l_bar += f"{percentage:3.0f}%|"
        r_bar = f"| {n_fmt}/{total_fmt} [{elapsed_str}<{remaining_str}, {rate_fmt}{postfix}]"

        if ncols:
            bar_width = max ( 1, ncols - len(l_bar) - len(r_bar) )
        else:
            bar_width = 46

        frac = min ( 1.0, max ( 0.0, n / total ) ) if total else 0.0
        filled = int ( round ( frac * bar_width ) )
        red_n = int ( round ( min ( 1.0, max ( 0.0, nerr / total ) ) * bar_width ) ) if total else 0
        red_n = min ( red_n, filled )
        green_n = filled - red_n
        empty_n = bar_width - filled

        block = '#' if ascii else '█'
        bar = ""
        if red_n > 0:
            bar += f"{RED}{block * red_n}{RESET}"
        if green_n > 0:
            bar += f"{GREEN}{block * green_n}{RESET}"
        bar += " " * empty_n
        return l_bar + bar + r_bar


class Progress:
    def __init__ ( self, dirs : Union[None,str,list] = None, 
                   waitForDirs : bool = True,
                   nmax : Optional[int] = None ):
        """ initialise, and start.
        :param dirs: if None, look for _V* and tmp* directories, else
        consider only the directories given.
        :param waitForDirs: if true, then wait for directories to appear.
        if false, stop, if no directories found
        """
        self.waitForDirs = waitForDirs
        self.previous = {}
        self.stats = {}
        self.dirs = dirs
        self.nmax = nmax
        self.parse( )
        self.show()

    def getDirs ( self, dirs : Union[None,str,list] = None ) -> list:
        """ given the user's specification of the directories,
        obtain the actual list """
        ndirs = []
        if dirs == None: # default entries
            ndirs = glob.glob ( "_V*" )
            ndirs += glob.glob ( "tmp*" )
        if type(dirs) == str: # entry with wildcards
            ndirs = [ dirs ] # single entry
            if "*" in dirs or "?" in dirs:
                ndirs = glob.glob ( dirs )
        if type(dirs) == list:
            ndirs = copy.deepcopy ( dirs )
        ret = []
        for d in ndirs:
            if d.endswith ( ".ini" ) or d.endswith ( ".py" ) or d.endswith(".png"):
                continue
            ret.append ( d )
        return ret

    def parse( self, dirs : Union[None,str,list] = None ):
        """ parse for directories
        :param dirs: if None, look for _V* and tmp* directories, else
        consider only the directories given.
        """
        if dirs == None:
            dirs = self.dirs
        ndirs = self.getDirs ( dirs )

        ctr = 0
        while len(ndirs)==0:
            t = (2.+ctr)**2
            if not self.waitForDirs: 
                return # asked to _not_ wait
            print ( f"[progress] could not find any usual directories. will wait for {t:.0f}s" )
            ctr+=1
            time.sleep ( t )
            if ctr>10:
                print ( f"[progress] waited enough, lets terminate." )
                sys.exit()
            # refresh the list of dirs
            ndirs = self.getDirs ( dirs )
            sys.exit()
        ret = {}
        for d in ndirs:
            npoints = len ( glob.glob ( f"{d}/T*slha" ) )
            nerr = 0
            ngood = 0
            for f in glob.glob ( f"{d}/results/T*.py" ):
                try:
                    if os.path.getsize ( f ) < MINSIZE:
                        nerr += 1
                    else:
                        ngood += 1
                except OSError:
                    pass # file vanished while we were looking at it
            ndone = nerr + ngood
            ret[d]= { "npoints": npoints, "ndone": ndone,
                      "nerr": nerr, "ngood": ngood }
        self.previous = self.stats
        self.stats = ret

    def pprint ( self ):
        print ( "[progress] stats", self.stats )

    def updateTQDM ( self, name : str, values : Dict, position : int ):
        """ update an entry in self.tqdms """
        fullname = os.path.basename ( name )
        fullname = f"{fullname:10s}"
        nmax = self.nmax
        if nmax in [ None, -1, 0 ]:
            nmax = values["npoints"]
        n = StackedTqdm ( desc=fullname, total = nmax, position = position,
                          unit = "pt",
                          nerr = values.get ( "nerr", 0 ),
                          ngood = values.get ( "ngood", 0 ) )
        self.tqdms[name]=n

    def show( self ):
        # self.pprint()
        self.tqdms = {}
        for i,(k,v) in enumerate ( self.stats.items() ):
            self.updateTQDM ( k, v, i )
        while True:
            time.sleep(.3)
            self.parse()
            for i,(k,v) in enumerate ( self.stats.items() ):
                if "npoints" in v and k in self.previous:
                    if "npoints" in self.previous[k]:
                        prevnpoints = self.previous[k]["npoints"]
                        if prevnpoints != v["npoints"]:
                            self.tqdms[k].reset ( v["npoints"] )
                if not k in self.tqdms:
                    if k in self.stats:
                        self.updateTQDM ( k, v, i )
                bar = self.tqdms[k]
                bar.nerr = v.get ( "nerr", 0 )
                bar.ngood = v.get ( "ngood", 0 )
                bar.update ( v["ndone"] - bar.n )
                # a file may change category without changing ndone,
                # so force a redraw to reflect the red/green split
                bar.refresh()


if __name__ == "__main__":
    p = Progress()
