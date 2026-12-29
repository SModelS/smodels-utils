#!/usr/bin/env python3

""" create the validation logo: the smodels logo plus a sketch of
validation exclusion curves (official vs SModelS). Writes
validation_logo.png next to this script. """

import os
import numpy as np
import matplotlib
matplotlib.use( "Agg" )
import matplotlib.pyplot as plt
import matplotlib.image as mpimg
from matplotlib.lines import Line2D

def makeLogo ( outfile : str = "validation_logo.png" ):
    fig = plt.figure( figsize = ( 7., 4.6 ), dpi = 150 )
    fig.patch.set_facecolor( "white" )
    gs = fig.add_gridspec( 2, 1, height_ratios = [ 2.6, 1.7 ], hspace = .34,
            left = .01, right = .99, top = .99, bottom = .01 )

    ## top: the smodels logo with the word "validation" below it
    axLogo = fig.add_subplot( gs[ 0 ] )
    logopath = os.path.join( os.path.dirname( os.path.abspath( __file__ ) ),
            "smodels-transparent.png" )
    img = mpimg.imread( logopath )
    axLogo.imshow( img )
    axLogo.axis( "off" )
    axLogo.text( .5, .0, "v a l i d a t i o n", ha = "center", va = "top",
            fontsize = 24, color = "#555555", style = "italic",
            family = "serif", transform = axLogo.transAxes )

    ## bottom: sketch of validation exclusion curves, lines only
    ax = fig.add_subplot( gs[ 1 ] )
    for spine in ax.spines.values():
        spine.set_color( "#888888" )
    x = np.linspace( 100, 1400, 300 )
    ## excluded at low masses: r > 1 below a diagonal boundary
    yoff = 950. - x * .62
    yoffS = yoff + 40. + 55. * np.sin( x / 160. )
    ax.plot( x, np.clip( yoff, 0., None ), color = "black", lw = 2.4,
            ls = "--", label = "official" )
    ax.plot( x, np.clip( yoffS, 0., None ), color = "#cc1111", lw = 2.4,
            label = "SModelS" )
    ax.set_xlim( 100, 1400 )
    ax.set_ylim( 0, 1000 )
    ax.set_xticks( [ 200, 400, 600, 800, 1000, 1200 ] )
    ax.set_yticks( [ 200, 400, 600, 800 ] )
    ax.set_xlabel( r"$m_{\mathrm{mother}}$ [GeV]", fontsize = 11, color = "#333333" )
    ax.set_ylabel( r"$m_{\mathrm{lsp}}$ [GeV]", fontsize = 11, color = "#333333" )
    ax.tick_params( labelsize = 8, colors = "#555555" )
    handles = [ Line2D( [ 0 ], [ 0 ], color = "black", lw = 2.4, ls = "--",
                    label = "official" ),
                Line2D( [ 0 ], [ 0 ], color = "#cc1111", lw = 2.4,
                    label = "SModelS" ) ]
    ax.legend( handles = handles, loc = "upper right", fontsize = 9,
            framealpha = .9, edgecolor = "#888888" )

    fig.savefig( outfile, dpi = 150, facecolor = "white",
            bbox_inches = "tight", pad_inches = .1 )
    print( f"[makeLogo] wrote {outfile}" )

if __name__ == "__main__":
    makeLogo()
