# Dataset cards

## Primary dataset for lesion stage: RIVA (2025)

| | |
|---|---|
| Source | Zenodo, DOI 10.5281/zenodo.17288879 (downloaded by `ml/colab_riva_stage.ipynb`); browser: https://beta-digitalpapsdb.exactas.uba.ar |
| Content | 959 PNG patches, 1024×1024 px, conventional Pap smears scanned at 40× (Grundium Ocus 40), from 115 anonymised patients at Hospital Bernardino Rivadavia, Buenos Aires |
| Labels | 26,158 nucleus-point annotations of 15,949 cells by up to 4 cytopathologists (Bethesda): SCC 1,586 · HSIL 1,835 · ASC-H 416 · LSIL 3,048 · ASC-US 356 · NILM 9,457 · INFL 8,190 · ENDO 1,270 |
| File names | `<slide diagnosis>_<slide number>_<patch>.png`, e.g. `HSIL_1_2.png`; slide = patient, used for grouped splits |
| Citation | P. Pérez Bianchi et al., *Scientific Data* 12, 1991 (2025), doi:10.1038/s41597-025-06280-2 |
| Terms | The article is CC BY-NC-ND 4.0; check the Zenodo record for the dataset licence before redistribution. Non-commercial academic use. |
| Whole-slide scans | Full-resolution SVS scans are not public except a few representative files (the team Drive's `ASCH_ASCUS.zip`, ~1 GB). They have **no cell labels**: use them for demos via `ml/wsi/tile_wsi.py`, not for training or evaluation. |

Known limitations: one hospital and scanner; patches were chosen by experts and over-represent lesion cells compared with real slides; ASC-US/ASC-H are rare and ambiguous.

# Herlev and SIPaKMeD (grade model)

Raw data is **not** committed to git (see `.gitignore`). Download it yourself.

## Primary dataset: Herlev (DTU/Herlev Pap-smear database, 2005)

| | |
|---|---|
| Source | https://mde-lab.aegean.gr/?p=21 → **smear2005.zip** (≈85 MB) |
| Content | 917 single-cell images, conventional Pap smear, Pap stain, BMP |
| Resolution | ≈0.201 µm/pixel |
| Labels | 7 classes assigned by cyto-technicians and clinicians |
| Citation | J. Jantzen, J. Norup, G. Dounias, B. Bjerregaard, "Pap-smear Benchmark Data for Pattern Classification", NiSIS 2005 |
| Terms | Research use; cite the database page and the paper above. Check the download page for current terms before any redistribution. |

Unzip so that the class folders sit directly under `ml/data/raw/herlev/`:

```
ml/data/raw/herlev/
  carcinoma_in_situ/  light_dysplastic/  moderate_dysplastic/  normal_columnar/
  normal_intermediate/  normal_superficiel/  severe_dysplastic/
```

Files ending in `-d.bmp` are segmentation masks and are skipped automatically.

### Class mapping used by this project

| Herlev class | Project label | Bethesda equivalent (approx.) |
|---|---|---|
| normal_superficiel, normal_intermediate, normal_columnar | `normal` | NILM |
| light_dysplastic | `low_grade` | LSIL (CIN 1) |
| moderate_dysplastic, severe_dysplastic, carcinoma_in_situ | `high_grade` | HSIL (CIN 2–3 / CIS) |

> These are **cytology grades of individual cells**, not cancer **stages**. Staging (FIGO) is a clinical
> process that cannot be determined from a Pap smear image.

### Known limitations
- Small (917 images) and heavily enriched for abnormal cells (~74 % abnormal), the opposite of a real
  screening population. Reported accuracy will not transfer to real-world prevalence.
- No patient identifiers are provided, so splits are done per image. Each image is a different cell,
  but cells from the same patient may still appear in both train and test; this is a known limitation.
- Single laboratory, single staining protocol and camera: expect a drop in performance on other labs' images.

## Optional second dataset: SIPaKMeD (2018)

| | |
|---|---|
| Source | https://www.cs.uoi.gr/~marina/sipakmed.html |
| Content | 4,049 isolated cells cropped from 966 cluster images; 5 classes |
| Citation | M. E. Plissiti et al., "SIPaKMeD: A new dataset for feature and image based classification of normal and pathological cervical cells in Pap smear images", IEEE ICIP 2018 |

To use it: in `ml/configs/train.yaml` set `data.root: ml/data/raw/sipakmed`, uncomment the SIPaKMeD
`class_map` lines (comment out Herlev's), and set `group_regex: "^(\\d+)_"` so crops from the same
cluster image stay in the same split. SIPaKMeD has no explicit dysplasia grades; the mapping of
koilocytotic → `low_grade` and dyskeratotic → `high_grade` is an approximation and must be stated in your report.
