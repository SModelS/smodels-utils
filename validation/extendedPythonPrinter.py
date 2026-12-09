"""
.. module:: extendedPythonPrinter
   :synopsis: pythonPrinter like in smodels but with extra nlls

.. moduleauthor:: Wolfgang Waltenberger <wolfgang.waltenberger@gmail.com>

"""

import sys
import os
from smodels.decomposition.topologyDict import TopologyDict
from smodels.matching.theoryPrediction import TheoryPredictionList,TheoryPrediction,TheoryPredictionsCombiner
from smodels.tools.ioObjects import OutputStatus
from smodels.tools.coverage import Uncovered
from smodels.base.physicsUnits import GeV, fb, TeV
from smodels.base.smodelsLogging import logger
from smodels.tools.printers.pythonPrinter import PyPrinter
from smodels.tools.printerTools import formatNestedDict
from smodels.statistics.basicStats import observed, apriori
from collections import OrderedDict
from typing import Optional
import unum
import time
try:
    from smodels.base.types import PathType
except ImportError as e:
    from smodels.base.smodels_types import PathType

class ExtendedPyPrinter(PyPrinter):
    def get_obs_pm1 ( self, obj ) -> tuple[float,float]:
        """ get the pm1 sigma band, for all smodels version """
        from smodels.statistics.basicStats import observed
        from smodels.installation import version
        smodels_version = version ( True )
        if smodels_version[1]==3:
            r_obs_p1 = obj.getRValue ( evaluationType = observed, nnSigma = 1 )
            r_obs_m1 = obj.getRValue ( evaluationType = observed, nnSigma = -1 )
        else:
            r_obs_p1 = obj.getRValue ( evaluationType = observed, pmSigma = 1 )
            r_obs_m1 = obj.getRValue ( evaluationType = observed, pmSigma = -1 )
        return self._round ( r_obs_p1 ), self._round ( r_obs_m1 )

    def addErrorsForRValues ( self, obj, resDict : dict ):
        """ for obj add the errors on the r values to resDict,
        monkey patch to also report the observed
        see PyPrinter.addErrorsForRValues (and we need to keep them in sync
        manually)
        """
        from smodels.statistics.basicStats import apriori, aposteriori
        r_e_p1 = obj.getRValue ( evaluationType = self.getTypeOfExpected(),
                nSigma = 1 )
        if r_e_p1 != None:
            resDict['r_expected_p1'] = self._round ( r_e_p1 )
        r_e_m1 = obj.getRValue ( evaluationType = self.getTypeOfExpected(),
                nSigma = -1 )
        if r_e_m1 != None:
            resDict['r_expected_m1'] = self._round ( r_e_m1 )
        # add only for expected
        r_obs_p1, r_obs_m1 = self.get_obs_pm1 ( obj )
        if r_obs_p1 != None:
             resDict['r_nn_p1'] = r_obs_p1
        if r_obs_m1 != None:
             resDict['r_nn_m1'] = r_obs_m1
        eULpre = obj.getUpperLimit ( evaluationType = apriori ).asNumber(fb)
        eULpost = obj.getUpperLimit ( evaluationType = aposteriori ).asNumber(fb)
        resDict['eULpre']=eULpre
        resDict['eULpost']=eULpost

    def __init__(self, output : str= 'stdout',
            filename : Optional[PathType]=None,
            outputFormat : str = 'version3'):
        PyPrinter.__init__(self, output, filename, outputFormat)

    def _formatTheoryPredictionList(self, obj: object) -> dict:
        """
        Format data of the TheoryPredictionList object.

        :param obj: A TheoryPredictionList object to be printed.
        """
        ExptRes = super()._formatTheoryPredictionList ( obj )["ExptRes"]
        doAugment = True
        if not doAugment:
            return {'ExptRes': newDicts }

        tps = {}
        for tp in obj._theoryPredictions:
            did = f"{tp.expResult.globalInfo.id}:{tp.dataId()}:{tp.dataType()}"
            tps[did] = tp
        newDicts = []
        for resDict in ExptRes:
            dtid = resDict["DataSetID"]
            aid = resDict["AnalysisID"]
            dt = resDict["dataType"]
            did = f"{aid}:{dtid}:{dt}"
            if not did in tps:
                print ( f"[extendedPythonPrinter] {did} not in tps??" )
                sys.exit()
            tp = tps[did]

            nllE = tp.nll ( evaluationType = apriori )
            resDict['nllE'] = self._round( nllE )
            nllA = tp.nll ( asimov = 0 )
            resDict['nllA'] = self._round( nllA )
            nll0A = tp.nll ( mu = 0, asimov = 0 )
            resDict['nll0A'] = self._round( nll0A )
            nllEA = tp.nll ( evaluationType = apriori,
                asimov = 0 )
            resDict['nllEA'] = self._round( nllEA )
            nll0 = tp.nll ( mu = 0 )
            resDict['nll0'] = nll0
            nll_min = tp.nll_min ( return_dict = True )
            if nll_min is not None:
                resDict['nll_min'] = nll_min['nll_min']
                resDict['mu_hat'] = nll_min['muhat']
                resDict['sigma_mu'] = nll_min['sigma_mu']
            newDicts.append ( resDict )

        return {'ExptRes': newDicts }

    def _formatTheoryPredictionsCombiner(self, obj: object) -> dict:
        """
        Format data of the TheoryPredictionsCombiner object.

        :param obj: A TheoryPredictionsCombiner object to be printed.
        """
        t = super()._formatTheoryPredictionsCombiner ( obj )
        resDict = t["CombinedRes"][0]

        nllE = obj.nll ( evaluationType = apriori )
        resDict['nllE'] = self._round( nllE )
        nllA = obj.nll ( asimov = 0 )
        resDict['nllA'] = self._round( nllA )
        nllEA = obj.nll ( evaluationType = apriori,
                asimov = 0 )
        resDict['nllEA'] = self._round( nllEA )

        if self.errorsforr:
            self.addErrorsForRValues ( obj, resDict )
        combRes = [ resDict ]
        return {'CombinedRes': combRes}

from smodels.tools.printers.printerRegistry import PrinterRegistry
## these two lines shouldnt be necessary, fix in 321
if "python" in PrinterRegistry.printers:
    PrinterRegistry.printers.pop ( "python" )
PrinterRegistry.register ( ExtendedPyPrinter, "python" )
