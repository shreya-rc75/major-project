# Dataset card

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
