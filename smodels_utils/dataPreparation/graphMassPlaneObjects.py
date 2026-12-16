#!/usr/bin/env python3

"""
.. module:: graphMassPlaneObjects
   :synopsis: Holds object representing one mass plane,
              for graphs

.. moduleauthor:: Michael Traub <michael.traub@gmx.at>
.. moduleauthor:: Andre Lessa <lessa.a.p@gmail.com>

"""

import logging
import numpy as np
from sympy import Eq, Float, Symbol, linsolve, linear_eq_to_matrix, solve
from sympy.parsing.sympy_parser import parse_expr
from smodels_utils.dataPreparation.dataHandlerObjects import ExclusionHandler
from smodels_utils.dataPreparation.massPlaneObjectsBase import MassPlaneBase, _evalAxes
from smodels_utils.helper.various import round_to_n
from typing import Dict, List, Optional, Union

FORMAT = '%(levelname)s in %(module)s.%(funcName)s() in %(lineno)s: %(message)s'
logging.basicConfig(format=FORMAT)
logger = logging.getLogger(__name__)

def _isSymmetrical ( axesDict : Dict ) -> bool:
    """Check if a parameters map is symmetrical, i.e. the second half of
    its entries repeats the first half (e.g. {0 : 'x', 1 : 'y', 2 : 'x', 3 : 'y'}).
    """
    if len ( axesDict ) % 2 == 1:
        return False ## odd number of entries
    n = len ( axesDict ) // 2
    return all ( axesDict[i] == axesDict[i + n] for i in range ( n ) )

class GraphMassPlane(MassPlaneBase):
    """
    Holds all information related to one mass plane, defined by a
    parameters map (e.g. {0 : 'x', 1 : 'y', 2 : 'x', 3 : 'y'}).
    The variables defined in infoAttr are passed to the corresponding
    txname to be written in txname.txt
    """

    @classmethod
    def getNiceAxes( cls, axesStr : Union[dict,str] ) -> Optional[str]:
        """
        Convert the axes definition format, e.g. {0 : 'x', 1 : 'y', 2 : 'x', 3 : 'y'}
        to a nicer format: x_y

        :param axesStr: string or dictionary defining the axes
        :return: string with a nicer representation of the axes
                 (more suitable for printing, in filenames)
        """
        axesDict = _evalAxes ( axesStr )
        if axesDict is None:
            return None
        axesDict = dict ( axesDict ) ## do not modify the caller's dictionary

        if _isSymmetrical ( axesDict ):
            n = len ( axesDict ) // 2
            for i in range ( n, 2 * n ):
                axesDict.pop ( i )
        ret = "_".join ( map ( str, axesDict.values() ) )
        return ret.replace ( "/","d" )

    def __init__( self, txDecay, parametersMap : Dict ) -> None:
        """
        initialize the mass plane related values and objects

        :param txDecay: object of type TxDecay
        :param parametersMap: dictionary mapping the branch particle index to the
                              plane coordinates, using the pre-defined 'x','y',..
                              symbols (e.g. {0 : 'x', 1 : 'y', 2 : 'x', 3 : 'y'})
        """
        self._initCommon ( txDecay )
        self.parametersMap = parametersMap
        self.xvars = list ( { Symbol ( str ( v ) ) for v in parametersMap.values() } )

    def _defaultDataCoordinateMap ( self ) -> Dict:
        """Return the default mapping of data columns to plane variables.

        For graph planes the value column follows the coordinate columns.

        :return: dictionary mapping the plane variables (and 'value') to
                 column indices
        """
        coordinateMap = super()._defaultDataCoordinateMap()
        coordinateMap["value"] = len ( self.xvars )
        return coordinateMap

    def _makeExclusionHandler ( self, dataLabel : str,
            coordinateMap : Dict ) -> ExclusionHandler:
        """Create the exclusion handler, passing the parameters map on."""
        return ExclusionHandler ( dataLabel, coordinateMap, self.xvars,
                                  self.parametersMap )

    def __str__( self ) -> str:
        return f"{self.parametersMap}"

    def getParticleMasses( self, **xMass ) -> List:
        """
        Translate a point of the plot, given by x- and y-values to a mass Array

        :param xMass: x,y,... values (length depends on the number of dimensions
                      of the plot). Keyword arguments must equal the variable name.
        :return: list containing floats, representing the masses of the
                 particles in GeV
        """
        ret = [ 0 ] * ( 1 + max ( self.parametersMap.keys() ) )
        for k, v in self.parametersMap.items():
            value = str ( v )
            for variable, mass in xMass.items():
                value = value.replace ( variable, str ( mass ) )
            ret[k] = eval ( value )
        return ret

    def getXYValues( self, parameters : List ) -> Optional[Dict]:
        """
        Translate a list of parameters (masses and widths) to a point in the plot.
        Returns a dictionary for the x and y coordinates.

        :param parameters: a list of masses and widths, corresponding to the
                           parametersMap
        :returns: {} if an error occurs,
                  else {'x': x-value in GeV as float, 'y' : y-value in GeV as float, ..}
        """
        eqs, free_symbols = set(), set()
        for index,param in self.parametersMap.items():
            value = parameters[index]
            if type(value) in [ float ]:
                rhs = round_to_n ( float ( value ), 10 )
            elif type(value) in [ tuple, list ]:
                rhs = round_to_n ( float ( value[1] ), 10 ) ## the second entry is the width
            elif value == "stable":
                rhs = 0.
            else:
                rhs = float ( "nan" )
            lhs = parse_expr ( str ( param ) )
            if type(lhs)==Float:
                lhs = round_to_n ( float(lhs), 10 )
            if lhs == 0. and rhs == 1.:
                continue # hack for now FIXME
            if type(lhs)==Float and type(rhs)==Float and \
                    1e-8 < abs ( lhs - rhs ) < 1.6:
                continue # hack for now FIXME
            e = Eq ( lhs, rhs )
            if e == True: ## take out trivial expressions
                continue
            if e == False: # if a numerical comparison is wrong, we can stop here
                return {}
            eqs.add ( e )
            for side in [ lhs, rhs ]:
                if hasattr ( side, "free_symbols" ):
                    free_symbols.update ( side.free_symbols )

        eqs = list(eqs)
        free_symbols = list(free_symbols)
        d = {}
        try:
            solutions = linsolve ( eqs, free_symbols )
            if len(solutions)>0:
                d = dict(zip(free_symbols,list(solutions)[0]))
        except Exception:
            pass
        if len(d) == 0:
            d = solve ( eqs, simplify=False )
        if len(d) == 0: # d == {} or d == []
            A, b = linear_eq_to_matrix(eqs, free_symbols)
            sol, residuals, _, _ = np.linalg.lstsq ( np.array(A, dtype=float),
                                                     np.array(b, dtype=float),
                                                     rcond=None )
            if sum(residuals)<1e-2:
                d = { k : v[0] for k, v in zip ( free_symbols, sol ) }

        if d == []:
            return {}
        return { str(k) : float(v) for k, v in d.items() }
