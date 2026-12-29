# validation

<div align="center">
  <img src="validation_logo.png" alt="SModelS validation" width="720">
</div>

A folder that contains everything needed for validating the SModelS
databases: running SModelS over grids of SLHA files, comparing the
results against the official experimental exclusions, and plotting
everything.

## runValidation.py

The main workhorse: runs the validation procedure defined in an ini
file. For every analysis / txname / axes combination selected in the
ini file, it runs SModelS over the SLHA files, stores the results in a
python dictionary, and creates the validation plots (pretty and/or
ugly), plus optional ratio and best-SR plots and SModelS Exclusion
JSON files.

Usage:

```sh
python3 runValidation.py -p validation.ini
```

Options:

- `-p`, `--parfile`: parameter file specifying the validation options
  `[validation_parameters.ini]`
- `-f`, `--force_build`: force building of the database pickle file
- `-k`, `--keep`: keep temp dir
- `-c`, `--cont`: continue a running production, i.e. don't remove the
  `running.dict` file
- `-s`, `--show`: show plots after producing them
- `-v`, `--verbose`: verbosity level (error, warning, info, debug)

### The validation ini file

The ini file (e.g. `validation.ini` or `validation_parameters.ini`)
defines everything about a validation run. Its sections:

- `[path]`: paths to the database (`databasePath`), the folder with
  the txname tar files (`slhaPath`), the smodels and smodels-utils
  installations.
- `[database]`: which analyses (`analyses`), txnames (`txnames`) and
  data selectors (`dataselector`, e.g. `combined`, `upperLimit`,
  `efficiencyMap`, or a specific signal region) to validate.
  `all` selects everything.
- `[options]`: the main steering section. Some of the most important
  options:
  - `prettyPlots`: `True`/`False`, `both` (pretty and ugly plots), or
    `dictonly` (only produce the python dictionaries, no plots)
  - `generateData`: run SModelS on the SLHA files (`True`), reuse
    existing data (`False`), or only if none are found (`ondemand`)
  - `limitPoints`: limit the number of model points (negative = all)
  - `ncpus`: number of processes
  - `axis`: validate only this axis instead of all axes from the
    database
  - `validationFolder` / `origValidationFolder`: where results are
    stored / where comparison results ("orig" info for ratio and
    red-black plots) are searched for
  - `drawExpected`, `drawChi2Line`, `extraInfo`, `preliminary`,
    `addLogo`, `style`, `legendplacement`: plot cosmetics
  - `createSModelSExclJson`: create an SModelS Exclusion JSON file
- `[drawPaperPlot]`: options for the pretty paper plot
  (`drawPaperPlot.py`), e.g. `enable`, `drawBestSR`, axis ranges.
- `[ratioPlot]`: options for the ratio plots (`plotRatio.py`),
  e.g. `enable`, `referenceId`.
- `[kfactors]`: k-factors per txname, applied to the theory
  predictions.

## drawPaperPlot.py

The plotting script for the red-black pretty paper plots: draws the
official (black) exclusion curves together with the SModelS (red)
exclusion lines, plus the expected +/- 1 sigma bands. Can be invoked
standalone:

```sh
python3 drawPaperPlot.py <analysis> <txname> [<axes>] [-d <database>] \
    [-D <dataselector>] [-k <kfactor>]
```

Options include `-f/--force-build` (rebuild validation data),
`-s/--show`, `--guess_blueband` (guess how to draw the blue +/- 1
sigma band so the original line stays centered), and many more. Most
drawing options can also be set in the `[drawPaperPlot]` section of
the validation ini file.

## plotRatio.py

Plots the ratio between two similar results, typically the ratio of
the upper limit from the official UL map and the upper limit computed
from combining the efficiency maps. The two results can be given
either via validation files (`-v1`, `-v2`) or via analysis/folder
names (`-a1`, `-a2`, `-f1`, `-f2`). Various options allow adjusting
labels, axes ranges, and the z (ratio) range. Example:

```sh
python3 plotRatio.py -v1 validation/<result1>.py -v2 validation/<result2>.py \
    -l1 <label1> -l2 <label2> -o ratios.png
```

## prettyMatplotlib.py

The module that creates the "pretty" matplotlib-based validation
plots: temperature plots of the r-values overlaid with the official
exclusion curves, nice axis labels and legends, expected +/- 1 sigma
bands, chi2 exclusion lines, and so on. It is imported and invoked by
`runValidation.py` (see the `prettyPlots` option); there is usually no
need to call it directly.

## uglyMatplotlib.py

The module that creates the "ugly" matplotlib-based validation plots:
a quick, minimal rendering of the validation data (r-values as
temperature plot) together with the official exclusion curves, used
for fast checks while validating. Also invoked by `runValidation.py`
(see the `prettyPlots` option); there is usually no need to call it
directly.
