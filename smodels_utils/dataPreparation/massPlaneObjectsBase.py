#!/usr/bin/env python3

"""
.. module:: massPlaneObjectsBase
   :synopsis: base class for massPlaneObjects and graphMassPlaneObjects.
   Holds object representing one mass plane

.. moduleauthor:: Michael Traub <michael.traub@gmx.at>
.. moduleauthor:: Andre Lessa <lessa.a.p@gmail.com>

"""

import sys
import string
import logging
import numpy as np
from sympy import var, Eq, lambdify, solve, N, sqrt
from scipy.spatial import Delaunay
from itertools import permutations
from smodels_utils.dataPreparation.dataHandlerObjects import DataHandler, ExclusionHandler
from typing import Any, Dict, List, Optional, Union
FORMAT = '%(levelname)s in %(module)s.%(funcName)s() in %(lineno)s: %(message)s'
logging.basicConfig(format=FORMAT)
logger = logging.getLogger(__name__)

#Define all available variables
#(The ordering is the default order assumed for columns in source txt files,
# or the x,y,.. bins in ROOT histograms or the x,y values in ROOT TGraphs and svg files)
#This order can be changed using the coordinates keyword in setSources or addSource.
allvars = x,y,z,w = var('x y z w')

hasWarned = { "emptystring": False }

def _lambdify ( a, b, c, dummify ):
    f = lambdify ( a, b, c, dummify=dummify )
    f.expr = f"{a}: {b}"
    return f

def _isEmptyAxesString ( axesStr : Optional[str] ) -> bool:
    """Check whether an axes string is empty.

    An error is logged only the first time an empty string is encountered.

    :param axesStr: axes string to check
    :return: True if the string does not contain an axes definition
    """
    if axesStr not in [ "", None, "None" ]:
        return False
    if not hasWarned["emptystring"]:
        logger.error ( "cannot build mass plane from empty string!" )
        hasWarned["emptystring"] = True
    return True

def _evalAxes ( axesStr : Union[str, Any] ) -> Optional[Any]:
    """Evaluate an axes definition.

    :param axesStr: axes definition, either as a string (e.g. '[[x,y],[x,y]]')
                    or as an already parsed object
    :return: the parsed axes, or None for an empty string
    """
    if axesStr == "":
        logger.error ( "Axes field is empty: cannot validate." )
        return None
    if isinstance ( axesStr, str ):
        return eval ( axesStr, { 'x' : x, 'y' : y, 'z' : z, 'w' : w } )
    return axesStr

def _isNumber ( value ) -> bool:
    """Return True if <value> is a number (int, float or numpy float)."""
    return isinstance ( value, ( np.floating, float, int ) )

def _distance ( first, second ):
    """Compute the distance between two mass values.

    The values may be plain numbers or (mass,width) tuples; a number is
    compared against the mass entry of a tuple.
    """
    ## I dont fully understand why there are cases where one value has a width
    ## and the other doesnt ....
    if _isNumber ( first ) and isinstance ( second, tuple ):
        return abs ( first - second[0] )
    if _isNumber ( second ) and isinstance ( first, tuple ):
        return abs ( first[0] - second )
    if _isNumber ( first ) and _isNumber ( second ):
        return abs ( first - second )
    d = 0.
    for xi, yi in zip ( first, second ):
        d += ( xi - yi )**2
    return sqrt ( d )

class MassPlaneBase(object):
    """
    Holds all information related to one mass plane
    a mass plane is defined by their axes.
    The variables defined in infoAttr are passed to the corresponding
    txname to be written in txname.txt
    """

    infoAttr = ['figureUrl','dataUrl','axes']
    allowedDataLabels = ['efficiencyMap','upperLimits','expectedUpperLimits',
                         'acceptanceMap',
                        'obsExclusion','obsExclusionP1','obsExclusionM1',
                        'expExclusion','expExclusionP1','expExclusionM1']

    def _initCommon ( self, txDecay ) -> None:
        """Initialise the state shared by all mass planes.

        :param txDecay: object of type TxDecay
        """
        self._txDecay = txDecay
        self.figureUrl = None
        self.dataUrl = None
        self.allInputFiles = []
        self._exclusionCurves = []

    @classmethod
    def fromString ( cls, txname, axesStr : str ) -> Optional["MassPlaneBase"]:
        """Build a mass plane from its string representation.

        :param txname: txname string (e.g. T1)
        :param axesStr: representation of the axes, e.g. '[[x,y],[x,y]]'
        :return: mass plane instance, or None for an empty string
        """
        if _isEmptyAxesString ( axesStr ):
            return None
        return cls._fromParsedString ( txname, eval ( axesStr ) )

    @classmethod
    def _fromParsedString ( cls, txname, parsed : Any ) -> "MassPlaneBase":
        """Build a mass plane from an already parsed axes expression.

        :param txname: txname string (e.g. T1)
        :param parsed: the evaluated axes expression
        :return: mass plane instance
        """
        return cls ( txname, parsed )

    def _defaultDataCoordinateMap ( self ) -> Dict:
        """Return the default mapping of data columns to plane variables.

        :return: dictionary mapping the plane variables (and 'value') to
                 column indices
        """
        dimensions = len ( self.xvars )
        coordinateMap = { xv : i for i, xv in enumerate ( allvars[:dimensions] ) }
        coordinateMap["value"] = -1  # the value column
        return coordinateMap

    def _makeDataHandler ( self, dataLabel : str, coordinateMap : Dict ) -> DataHandler:
        """Create the data handler for a non-exclusion data source."""
        return DataHandler ( dataLabel, coordinateMap, self.xvars,
                             str ( self._txDecay ) )

    def _makeExclusionHandler ( self, dataLabel : str,
            coordinateMap : Dict ) -> ExclusionHandler:
        """Create the data handler for an exclusion-curve data source."""
        return ExclusionHandler ( dataLabel, coordinateMap, self.xvars )

    def addSource ( self, dataLabel : str, dataFile : str,
            dataFormat : Optional[str] = None,
            objectName : Optional[str] = None,
            index : Union[List, str, int, None] = None,
            unit = None, coordinateMap : Optional[Dict] = None,
            scale = None, **args ) -> None:
        """Defines a single data source for the plane.

        :param dataLabel: String with the dataLabel. Possible data labels are
                          defined in allowedDataLabels
                          (e.g. efficiencyMap, upperLimits, expectedUpperLimits,...)
        :param dataFile: String with the file path to the data file.
        :param dataFormat: String with the file format for the data file, e.g.
                           root, csv, embaked. If None, the file extension is used.
        :param objectName: String with the object name stored in root-file or cMacro
        :param index: Index for objects in listOfPrimitives of ROOT.TCanvas.
                      If a string and a csv file, it specifies the value of the
                      constraint (see coordinateMap). If a list, entries get added
                      up. If a dictionary, entries get added up with values as weights.
        :param unit: String with unit for data (e.g. 'fb', None, 'pb', ...).
                     Similar to "scale", it can also be used to re-scale the data,
                     either via a '*' or a '/' symbol.
        :param coordinateMap: Dictionary with the mapping of txt file columns
                              to the x,y,... coordinates (e.g. {x : 0, y: 1, 'ul' : 2}).
                              'constraint' lists the constraint that needs to match
                              "index", see index.
        :param scale: Float to re-scale the data
        """
        if dataFormat is None:
            dataFormat = dataFile.rsplit ( ".", 1 )[-1]
            logger.info ( f"setting data format to '{dataFormat}'" )
        self.allInputFiles.append ( dataFile )

        if dataLabel not in self.allowedDataLabels:
            logger.error ( f"Data label {dataLabel} is not allowed. Try one of: {', '.join(self.allowedDataLabels)}." )
            sys.exit()

        if "exclusion" not in dataLabel.lower():
            if not coordinateMap:
                coordinateMap = self._defaultDataCoordinateMap()
            dataObject = self._makeDataHandler ( dataLabel, coordinateMap )
        else:
            #Define the default 1D coordinate mapping for exclusion curves
            if not coordinateMap:
                coordinateMap = { x : 0, y : 1, 'value' : None }
                if y not in self.xvars:  # 1d data
                    coordinateMap = { x : 0, 'value' : None }
            dataObject = self._makeExclusionHandler ( dataLabel, coordinateMap )
            self._exclusionCurves.append ( dataObject )

        dataObject.dataUrl = self.dataUrl
        dataObject.setSource ( dataFile, dataFormat, objectName, index, unit,
                               scale, **args )
        #Store it as a mass plane attribute:
        setattr ( self, dataLabel, dataObject )

    def setBranch ( self, branchNumber : int, branchMasses : List ) -> None:
        """
        Set masses for branch branchNumber.

        :param branchNumber: index of the branch
        :param branchMasses: list containing the equations which relate the
        physical masses and the plane coordinates, using the pre-defined 'x','y',.. symbols.
        (e.g. [x,y]) or ['*'] for a wildcard branch.
        """
        axesClass = WildAxes if branchMasses == [ '*' ] else Axes
        if len ( self.branches ) <= branchNumber:
            self.branches.append ( axesClass.fromConvert ( branchMasses ) )
        else:
            self.branches[branchNumber] = axesClass.fromConvert ( branchMasses )

    def _removePoints_ ( self, points, obj ):
        """ remove all points within an area spanned by <points> """
        hull = Delaunay ( points )
        newdata=[]
        for i in obj.data:
            p = [ i[x], i[y] ]
            if hull.find_simplex ( p ) == -1: ## not in a cut-out region
                newdata.append ( i )
            else:
                logger.info ( f"removing point {p} as it is in cut-out region." )
        obj.data = newdata

    def removeArea ( self, points ):
        """ remove all points within an area spanned by <points> """
        points.append ( points[0] ) ## close the polygon
        for dataLabel in [ "efficiencyMap", "upperLimits", "expectedUpperLimits" ]:
            if hasattr ( self, dataLabel ):
                self._removePoints_ ( points, getattr ( self, dataLabel ) )

    def setSources ( self, dataLabels : List, dataFiles : List, dataFormats : List,
                   objectNames : Optional[List] = None, indices : Optional[List] = None,
                   units : Optional[List] = None, coordinates : Optional[List] = None,
                   scales : Optional[List] = None, **args ):
        """
        Defines the data sources for the plane.

        :param dataLabels: List of strings with the dataLabels
                          possible data labels are defined in allowedDataLabels
                          (e.g. efficiencyMap, upperLimits, expectedUpperLimits,...)
        :param dataFiles: List of strings with the file paths
                          to the data files.
        :param dataFormats: List of strings with the file formats
                          for the data files.
        :param objectNames: List of object names stored in root-file or cMacro.
                            String appearing in title of csv table in csv files.
        :param indices: List of indices objects in listOfPrimitives of ROOT.TCanvas
        :param units: List of strings with units for objects (e.g. 'fb', None, ...)
        :param coordinates: Lists of dictionaries with the mapping of txt file columns
                          to the x,y,... coordinates (e.g. {x : 1, y: 2, 'value' :3})
        :param scales: Lists of floats to rescale the data

        """
        self.allInputFiles.extend ( dataFiles )

        #Make sure input is consistent:
        optionalInput = { "objectNames": objectNames, "indices": indices,
                         "units": units,"coordinates": coordinates,"scales": scales }
        allInput = { "dataFiles": dataFiles, "dataLabels": dataLabels,
                     "dataFormats": dataFormats }
        allInput.update ( optionalInput )
        for key, inputList in allInput.items():
            if inputList is None and key in optionalInput:
                allInput[key] = [None]*len(dataFiles)
            if not isinstance(allInput[key],list):
                logger.error(f"Input {key} must be a list" )
                sys.exit()
            if len(allInput[key]) != len(dataFiles):
                logger.error(f"Length of lists is inconsistent: ``{key}'' has {len(allInput[key])} entries -- should have {len(dataFiles)}.." )
                sys.exit()

        for i,dataFile in enumerate(dataFiles):
            self.addSource ( allInput["dataLabels"][i], dataFile,
                             allInput["dataFormats"][i], allInput["objectNames"][i],
                             allInput["indices"][i], allInput["units"][i],
                             allInput["coordinates"][i], allInput["scales"][i],
                             **args )


class Axes(object):

    """
    Holds the axes information for one branch of a singe mass plane.
    No units supported!
    """

    hasWarned = {}

    def __init__(self, massEqs, massVars, widthVars=None ):

        """
        Initialize a list of sympy.core.relational.Equality-object
        Those objects can only contain the variables:
        x, y, z

        :param massEqs: Full list of equations for the branch masses.
                        Each list entry must be a Equalty-object in terms of x,y,z.
        :param massVars: Full list of mass variables (sympy symbol object).
        :param widthVars: Full list of width variables (sympy symbol object).

        """

        if not isinstance(massEqs,list):
            logger.error("Masses must be a list")
            sys.exit()

        self._equations = massEqs[:] #Store equations
        self._massVars = massVars[:] #Store mass variables
        self._widthVars = widthVars[:] if widthVars else [] #Store width variables

        #Already define the functions and plot dimensions:
        self._setXYFunction()

    @classmethod
    def fromConvert(cls, massEqs):

        """
        build an instance of Axes from the given parameters

        :param massEqs:  Full list of equations for the branch masses.
                        Each list entry must be a Equalty-object in terms of x,y,z,
                        or a (mass,width) tuple of such equations.
        :return: Axes-object
        """

        if not isinstance(massEqs,list):
            logger.error('Mass must be a list of equations')
            sys.exit()

        #Define mass and width variables:
        massVars,widthVars = [], []
        for im in range(len(massEqs)):
            massVars.append(var(f"Mass{string.ascii_uppercase[im]}"))
            widthVars.append(var(f"Width{string.ascii_uppercase[im]}"))

        #New format:
        allEqs = []
        for im,massEq in enumerate(massEqs):
            if isinstance(massEq,tuple): # mass and width are given
                allEqs.append(Eq(massVars[im],N(massEq[0],5)))
                allEqs.append(Eq(widthVars[im],N(massEq[1],2)))
            else:
                allEqs.append(Eq(massVars[im],N(massEq,5)))
        allEqs = sorted(allEqs, key = lambda eq: eq.args[0].name)

        return cls(allEqs,massVars,widthVars)

    def _getMassFunction(self):

        """
        Build a function to compute the mass array for given x,y, .. values.
        The input variables are the ones defined in self._xvars.
        :return: lambdify function which returns the mass array given the input variables.
        """

        #Solve the equations for masses and widths:
        masses = solve(self._equations,self._massVars,dict=True)[0]
        self._massFunctions = [ _lambdify(self._xvars,masses[m],'math',dummify=False)
                                for m in self._massVars ]
        self._widthFunctions = []
        self._widthIndices = [] ## take note of where width info was given
        widthSolutions = solve(self._equations,self._widthVars,dict=True)
        if len(widthSolutions)==0:
            return
        for i,w in enumerate(self._widthVars):
            try:
                wfunc = _lambdify(self._xvars,widthSolutions[0][w],'math',dummify=False)
                self._widthFunctions.append ( wfunc )
                self._widthIndices.append ( i )
            except KeyError: ## does not have to be given!
                pass

    def getParticleMasses(self,**xMass):

        """
        translate a point of the plot, given by x,y,.. values to a mass Array
        :param xMass: x,y,... values (length depends on the number of dimensions of the plot)
                     Keyword arguments must equal the variable name.
        :return: list containing floats, representing the masses of the particles in GeV
        """

        if not self._equations:
            return []

        #If mass function has not yet been created, create it now:
        if '_massFunctions' not in self.__dict__:
            self._getMassFunction()

        #Create dictionary with input values
        xValues = {}
        for xv in self._xvars:
            if str(xv) not in xMass:  #Missing a variable
                self.error(f"Input variable {xv} missing for computing mass")
                return []
            value = xMass[str(xv)]
            if isinstance(value,str):
                self.warn(f"Input variable ''{xv}'' has a string value of ''{value}''. Will skip entry." )
                return []
            xValues[str(xv)] = value

        massArray = [mfunc(**xValues) for mfunc in self._massFunctions]
        widthArray = [wfunc(**xValues) for wfunc in self._widthFunctions]
        #Combine masses and widths into (mass,width) tuples, where widths are given:
        combinedArray = []
        widthCtr = 0
        for i,m in enumerate(massArray):
            if i in self._widthIndices:
                combinedArray.append ( (m,widthArray[widthCtr]) )
                widthCtr += 1
            else:
                combinedArray.append ( m )
        return combinedArray

    def _setXYFunction(self):

        """
        Using the equations defined for the axes (branch),
        builds a function to compute the x,y,z values for a given
        mass array. It verifies the number of variables appearing in
        equations and solve for them. The system should not be underconstrained.
        :return: lambdify function
        """

        self._xyFunction = {}
        self._xvars = []
        self._nArguments = 0
        if not self._equations:
            return

        xvars = []
        for eq in self._equations:
            for v in eq.free_symbols:
                if v in allvars and v not in xvars:
                    xvars.append(v)

        #Vars defines the number of variables to be solved for:
        nvars = len(xvars)
        self._nArguments = nvars
        if nvars > len(self._equations):
            logger.debug( f'Underconstrained system. We have {nvars} variables and {len(self._equations)} equations' )
            self._xvars = xvars
            return

        #Solve for variables in xvars using nvars equations:
        xy = {}
        for eqs in permutations(self._equations,nvars):
            solution = solve(eqs,xvars,dict=True)
            if not solution:
                continue
            if not isinstance(solution,list) or len(solution) > 1:
                logger.error(f"Something wrong with the result from solve: {str(solution)}")
                sys.exit()
            xy = solution[0]
            if len(xy) == nvars: #Found a full solution
                break
            xy = { v : None for v in xvars } #Partial solution, reset and try next

        for sol in xy.values():
            if not sol:
                logger.error("Could not solve the equations for the x,y,... values.\nCheck the mass plane definition.")
        self._xy = xy
        self._xvars = sorted(self._xy.keys(), key= lambda xv: str(xv))  #Variables appearing in branch in correct order

        #Define xy function as dictionary:
        #dummify=False allows to keep MassA,MassB,... as valid argument keywords:
        #(make sure the MassA,MassB,.. values are passed as keywords)
        self._xyFunction = {}
        for xv in self._xvars:
            self._xyFunction[xv] = _lambdify(self._massVars+self._widthVars,xy[xv],'math',dummify=False)

    def tuplesInMassContainer ( self, massArray ):
        """Return True if the mass array contains (mass,width) tuples."""
        return any ( isinstance ( mass, tuple ) for mass in massArray )

    def _logOnce ( self, line : str, logFunc ):
        """Log <line> with <logFunc>, suppressing repeated messages."""
        if line not in self.hasWarned:
            self.hasWarned[line] = 0
        self.hasWarned[line] += 1
        if self.hasWarned[line] < 2:
            logFunc ( line )

    def warn ( self, line ):
        self._logOnce ( line, logger.warning )

    def error ( self, line ):
        self._logOnce ( line, logger.error )

    def getXYValues ( self, massArray : List,
            widthArray : Optional[List] = None ) -> Optional[Dict]:
        """
        translate a mass array (for single branch) to a point of the plot

        :param massArray: list containing floats, representing the masses of the
                          particles in GeV. May also contain (mass,width) tuples.
        :param widthArray: list containing the widths of the particles in GeV,
                           or None if no width info is available.
        :return: None if the mass array does not satify the mass equations.
                Otherwise, returns a dictionary:
                {'x' : x-value in GeV as float, 'y' : y-value in GeV as float,...}
        """
        if not massArray:
            return {}

        if '_xyFunction' not in self.__dict__:
            self._setXYFunction()

        massInput = {}
        if widthArray is None and len(massArray) > len(self._massVars) and \
                len(self._widthVars) > 0:
            ## it seems the widths ended up in the mass array
            widthArray = massArray[1::2]
            massArray = massArray[0::2]

        for im,mass in enumerate(massArray):
            if isinstance(mass,tuple):
                massInput[ str(self._massVars[im]) ] = mass[0]
                massInput[ str(self._widthVars[im]) ] = mass[1]
            elif im < len(self._massVars):
                massInput[ str(self._massVars[im]) ] = mass

        if widthArray is None: # no width info given, fill up with Nones
            for wvar in self._widthVars:
                massInput.setdefault ( str(wvar), None )
        else:
            for im,width in enumerate(widthArray):
                if im < len(self._widthVars):
                    massInput[ str(self._widthVars[im]) ] = width

        #Fill up missing mass/width entries with None, so the xy functions can be called:
        for l in string.ascii_uppercase[:len(massArray)]:
            massInput.setdefault ( f"Mass{l}", None )
            massInput.setdefault ( f"Width{l}", None )

        xValues = {}
        #Get the function for each x,y,.. variable and compute its value
        for xv,xfunc in self._xyFunction.items():
            fexpr = str ( xfunc.expr )
            cleanedInput = {}
            for k,v in massInput.items():
                if k not in fexpr:
                    self.warn ( f"key {k} is not in func {fexpr}!!" )
                else:
                    cleanedInput[k]=v
            xValues[str(xv)] = xfunc(**cleanedInput)

        #Now check if the x,y,.. values computed give the massArray back:
        newMass = self.getParticleMasses(**xValues)

        for im,m in enumerate(newMass[:len(massArray)]):
            if _distance ( m, massArray[im] ) > 0.11: #Masses differ
                return None
        return xValues

    def __str__(self):

        parts = []
        for equation in self._equations:
            eqStr = str ( equation ).replace(" ","")
            if "==" in eqStr:
                subParts = eqStr.split("==")
                eqStr = 'Eq(%s,%s)' %(subParts[0], subParts[1])
            parts.append ( eqStr )
        return "_".join ( parts )

class WildAxes(Axes):

    """
    Holds the axes information for a wildcard branch ('*') of a singe mass plane,
    i.e. a branch that matches any masses.
    No units supported!
    """

    @classmethod
    def fromConvert(cls, massEqs):

        """
        build a wildcard branch, that matches any masses

        :param massEqs: ignored, any masses match
        :return: WildAxes-object
        """

        return cls([],[])


    def getXYValues(self,massArray, width=None):

        return None

    def getParticleMasses(self,**xMass):

        return '*'
