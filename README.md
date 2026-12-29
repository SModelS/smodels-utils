
<div align="center">
  <img src="pics/smodels-utils-banner.svg" alt="smodels-utils: the SModelS logo, with wrench and gears" width="640">
</div>

# smodels-utils

**The toolbox around [SModelS](http://github.com/SModelS/smodels)** — a repository to store and preserve codes and
data *around* SModelS that are not actually part of smodels-proper: database preparation and validation,
data merging, likelihood combination, statistics and machine-learning studies, and much more.

> [!CAUTION]
> **The code in this repository is public but not published and comes with no guarantees. Your mileage may vary!**

The current main branch is intended to work with **SModelS 3.x**.

## Highlights

* **database validation** — everything needed for validating the SModelS databases: running SModelS over grids of
  SLHA files, comparing the results against the official experimental exclusions, and plotting everything.
  See [Validation](https://smodels.github.io/docs/Validation) and [./validation](./validation).
* **data preparation** — code to facilitate adding new experimental results to the database:
  [./smodels_utils/dataPreparation](./smodels_utils/dataPreparation/)
* **wiki generation** — code to automatically produce many of the wiki pages on
  [https://smodels.github.io](https://smodels.github.io) in markdown syntax
* **fastlim results** — code to port fastlim results to smodels: [./fastlim_tools](./fastlim_tools/)
* **bibtex and plots** — code to write bibtex files with all analysis results, visualise and plot simplified
  models and SMS results, etc. etc. etc. (in several of the directories below)

## Repository layout

| folder | contents |
| --- | --- |
| [./bin](./bin/) | all sorts of command-line scripts: building, comparing and listing databases, checking analyses and URLs, counting citations and analyses, wiki-page generation, … |
| [./BrowserGUI](./BrowserGUI/) | a browser-based GUI for inspecting the database and its Feynman graphs |
| [./clip](./clip/) | scripts for the Vienna batch system |
| [./combinations](./combinations/) | studies on combining experimental results (combination matrices, likelihood plots) |
| [./combine](./combine/) | combining pyhf datacards |
| [./conservatism](./conservatism/) | estimating the conservatism of the experimental searches |
| [./covariances](./covariances/) | code and data around combining likelihoods and covariance matrices |
| [./distribution](./distribution/) | scripts to create the official SModelS database tarballs (clean, non-aggregated, superseded, fastlim variants) |
| [./etc](./etc/) | configuration files and small auxiliary inputs |
| [./fastlim_tools](./fastlim_tools/) | porting fastlim results to smodels |
| [./gambit](./gambit/) | snippets to run SModelS from within [GAMBIT](https://github.com/GambitBS/GAMBIT) |
| [./icons](./icons/) | icons for the Feynman graphs (and the SModelS logo) |
| [./lhe](./lhe/) | sample LHE event files |
| [./lhada](./lhada/) | code and files related to LHADA |
| [./log](./log/) | log output |
| [./machineLearning](./machineLearning/) | toy machine-learning studies |
| [./mcmc](./mcmc/) | code about MCMC walks in model space |
| [./ml](./ml/) | neural-network experiments for cross-section and likelihood predictions |
| [./pics](./pics/) | pictures, e.g. the banner above |
| [./pyhfintegration](./pyhfintegration/) | work on integrating [pyhf](https://github.com/scikit-hep/pyhf) likelihoods into SModelS |
| [./share](./share/) | shared code used by the `smodels_utils` package |
| [./singularity](./singularity/) | recipes for creating singularity containers for smodels |
| [./slha](./slha/) | SLHA input files for the validation plots |
| [./smodels_utils](./smodels_utils/) | the main python package: [dataPreparation](./smodels_utils/dataPreparation/), [checks](./smodels_utils/checks/), [helper](./smodels_utils/helper/), [morexsecs](./smodels_utils/morexsecs/), [plotting](./smodels_utils/plotting/), [bibtexs](./smodels_utils/bibtexs/) |
| [./smsgraphs](./smsgraphs/) | automatically generated SMS / topology graphs |
| [./spey_tools](./spey_tools/) | tools around the [Spey](https://spey-doc.github.io/) likelihood backend |
| [./stats_ml](./stats_ml/) | statistics and machine-learning studies |
| [./symbolic](./symbolic/) | first attempts at symbolically regressing the SModelS database |
| [./test](./test/) | the test suite: run it via [./test/runCompleteTestSuite.py](./test/runCompleteTestSuite.py) |
| [./tinydb](./tinydb/) | an ultra-small test database |
| [./truncated_gaussians](./truncated_gaussians/) | studies on truncated-Gaussian likelihood approximations |
| [./validation](./validation/) | validation of the SModelS databases (see [Validation](https://smodels.github.io/docs/Validation)) |

## Getting started

```sh
git clone https://github.com/SModelS/smodels-utils.git
cd smodels-utils
pip install -r requirements.txt
```

Most of the code assumes a working [SModelS 3.x](http://github.com/SModelS/smodels) installation.

## Links

* SModelS main package: <http://github.com/SModelS/smodels>
* SModelS wiki: <https://smodels.github.io>
* SModelS documentation: <https://smodels.github.io/docs>
