# Real RIVA test fixture

Two real Pap-smear image patches and their raw doctor annotations (percent coordinates, up to four
annotators), copied from the RIVA repository (`Raw annotations and clustering/imgs_not_in_RIVA/` and
`RIVA/annotations_all_2025-05-15.csv`): https://github.com/LIA-DiTella/RIVA

Licence: CC BY 4.0 (as stated in that repository). Cite: P. Pérez Bianchi et al., "RIVA: An Image Dataset of
Conventional Pap Smear Cytology with Multiple Independent Annotations", Scientific Data 12, 1991 (2025).

Used to test the annotation parser and the nucleus detector on real data. These images are not part of the
released RIVA set, so they never overlap with training data.
