# LOINC codes MedUI uses

MedUI finds laboratory results in Best Practice by the LOINC code the laboratory sent with them. These are the
codes in this release, with their names and status copied unchanged from LOINC version 2.83. MedUI's screens use
its own shorter labels. A practice can add other codes to its result tokens (Admin → Practice Protocols).

This material contains content from LOINC (http://loinc.org). LOINC is copyright © Regenstrief Institute, Inc. and
the Logical Observation Identifiers Names and Codes (LOINC) Committee and is available at no cost under the license
at http://loinc.org/license. LOINC® is a registered United States trademark of Regenstrief Institute, Inc.

## Codes to check

A laboratory sometimes sends a code whose LOINC name is not the test it reports. For these codes, MedUI's use
differs from the LOINC name. Check them against your own laboratories' results:

- **43396-1** is non-HDL cholesterol by mass (mg/dL); it has been sent with results in mmol/L.
- **50210-4** is eGFR from cystatin C; MedUI reads it as an eGFR, beside those from creatinine.
- **15423-7** is a general "service comment"; MedUI reads it as an eGFR only when its unit starts with mL/min.
- **5271-2** is a parietal cell antibody titre, which has been sent with vitamin B12 results; MedUI reads it as B12
  only in pmol/L, pg/mL or ng/L.
- **32343-6** is urate in any specimen; MedUI reads it as serum urate, in mmol/L only.

Some laboratories send local codes of their own, such as those beginning `AUSLAB^`. Those are not LOINC codes.

## The codes

| LOINC_NUM | LONG_COMMON_NAME | STATUS |
|---|---|---|
| 704-7 | Basophils [#/volume] in Blood by Automated count | ACTIVE |
| 711-2 | Eosinophils [#/volume] in Blood by Automated count | ACTIVE |
| 713-8 | Eosinophils/Leukocytes in Blood by Automated count | ACTIVE |
| 718-7 | Hemoglobin [Mass/volume] in Blood | ACTIVE |
| 731-0 | Lymphocytes [#/volume] in Blood by Automated count | ACTIVE |
| 736-9 | Lymphocytes/Leukocytes in Blood by Automated count | ACTIVE |
| 742-7 | Monocytes [#/volume] in Blood by Automated count | ACTIVE |
| 751-8 | Neutrophils [#/volume] in Blood by Automated count | ACTIVE |
| 770-8 | Neutrophils/Leukocytes in Blood by Automated count | ACTIVE |
| 777-3 | Platelets [#/volume] in Blood by Automated count | ACTIVE |
| 787-2 | MCV [Entitic mean volume] in Red Blood Cells by Automated count | ACTIVE |
| 789-8 | Erythrocytes [#/volume] in Blood by Automated count | ACTIVE |
| 1742-6 | Alanine aminotransferase [Enzymatic activity/volume] in Serum or Plasma | ACTIVE |
| 1743-4 | Alanine aminotransferase [Enzymatic activity/volume] in Serum or Plasma by With P-5'-P | ACTIVE |
| 1744-2 | Alanine aminotransferase [Enzymatic activity/volume] in Serum or Plasma by No addition of P-5'-P | ACTIVE |
| 1754-1 | Albumin [Mass/volume] in Urine | ACTIVE |
| 1920-8 | Aspartate aminotransferase [Enzymatic activity/volume] in Serum or Plasma | ACTIVE |
| 1988-5 | C reactive protein [Mass/volume] in Serum or Plasma | ACTIVE |
| 2064-4 | Ceruloplasmin [Mass/volume] in Serum or Plasma | ACTIVE |
| 2085-9 | Cholesterol in HDL [Mass/volume] in Serum or Plasma | ACTIVE |
| 2132-9 | Cobalamin (Vitamin B12) [Mass/volume] in Serum or Plasma | ACTIVE |
| 2157-6 | Creatine kinase [Enzymatic activity/volume] in Serum or Plasma | ACTIVE |
| 2170-9 | Deprecated Cobalamin [Mass/volume] in Serum | DEPRECATED |
| 2276-4 | Ferritin [Mass/volume] in Serum or Plasma | ACTIVE |
| 2284-8 | Folate [Mass/volume] in Serum or Plasma | ACTIVE |
| 2324-2 | Gamma glutamyl transferase [Enzymatic activity/volume] in Serum or Plasma | ACTIVE |
| 2532-0 | Lactate dehydrogenase [Enzymatic activity/volume] in Serum or Plasma | DISCOURAGED |
| 2601-3 | Magnesium [Moles/volume] in Serum or Plasma | ACTIVE |
| 2823-3 | Potassium [Moles/volume] in Serum or Plasma | ACTIVE |
| 2857-1 | Prostate specific Ag [Mass/volume] in Serum or Plasma | ACTIVE |
| 2885-2 | Protein [Mass/volume] in Serum or Plasma | ACTIVE |
| 2890-2 | Protein/Creatinine [Mass Ratio] in Urine | ACTIVE |
| 2951-2 | Sodium [Moles/volume] in Serum or Plasma | ACTIVE |
| 3016-3 | Thyrotropin [Units/volume] in Serum or Plasma | ACTIVE |
| 4537-7 | Erythrocyte [Sedimentation Rate] in Blood by Westergren method | ACTIVE |
| 4544-3 | Hematocrit [Volume Fraction] of Blood by Automated count | ACTIVE |
| 4548-4 | Hemoglobin A1c/Hemoglobin.total in Blood | ACTIVE |
| 5271-2 | Parietal cell Ab [Titer] in Serum by Immunofluorescence | ACTIVE |
| 5905-5 | Monocytes/Leukocytes in Blood by Automated count | ACTIVE |
| 6690-2 | Leukocytes [#/volume] in Blood by Automated count | ACTIVE |
| 6768-6 | Alkaline phosphatase [Enzymatic activity/volume] in Serum or Plasma | ACTIVE |
| 9830-1 | Cholesterol.total/Cholesterol in HDL [Mass Ratio] in Serum or Plasma | ACTIVE |
| 10334-1 | Cancer Ag 125 [Units/volume] in Serum or Plasma | ACTIVE |
| 10535-3 | Digoxin [Mass/volume] in Serum or Plasma | ACTIVE |
| 12841-3 | Prostate Specific Ag Free/Prostate specific Ag.total in Serum or Plasma | ACTIVE |
| 13457-7 | Cholesterol in LDL [Mass/volume] in Serum or Plasma by calculation | ACTIVE |
| 13965-9 | Homocysteine [Moles/volume] in Serum or Plasma | ACTIVE |
| 14334-7 | Lithium [Moles/volume] in Serum or Plasma | ACTIVE |
| 14631-6 | Bilirubin.total [Moles/volume] in Serum or Plasma | ACTIVE |
| 14635-7 | 25-hydroxyvitamin D3 [Moles/volume] in Serum or Plasma | ACTIVE |
| 14646-4 | Cholesterol in HDL [Moles/volume] in Serum or Plasma | ACTIVE |
| 14647-2 | Cholesterol [Moles/volume] in Serum or Plasma | ACTIVE |
| 14648-0 | Chylomicrons [Moles/volume] in Serum or Plasma | ACTIVE |
| 14685-2 | Cobalamin (Vitamin B12) [Moles/volume] in Serum or Plasma | ACTIVE |
| 14723-1 | Ferritin [Moles/volume] in Serum or Plasma | ACTIVE |
| 14732-2 | Folate [Moles/volume] in Serum or Plasma | ACTIVE |
| 14749-6 | Glucose [Moles/volume] in Serum or Plasma | ACTIVE |
| 14768-6 | Glucose [Moles/volume] in Serum or Plasma --baseline | ACTIVE |
| 14771-0 | Fasting glucose [Moles/volume] in Serum or Plasma | ACTIVE |
| 14775-1 | Hemoglobin [Mass/volume] in Arterial blood by Oximetry | ACTIVE |
| 14804-9 | Lactate dehydrogenase [Enzymatic activity/volume] in Serum or Plasma by Lactate to pyruvate reaction | ACTIVE |
| 14805-6 | Lactate dehydrogenase [Enzymatic activity/volume] in Serum or Plasma by Pyruvate to lactate reaction | ACTIVE |
| 14913-8 | Testosterone [Moles/volume] in Serum or Plasma | ACTIVE |
| 14920-3 | Thyroxine (T4) free [Moles/volume] in Serum or Plasma | ACTIVE |
| 14927-8 | Triglyceride [Moles/volume] in Serum or Plasma | ACTIVE |
| 14928-6 | Triiodothyronine (T3) Free [Moles/volume] in Serum or Plasma | ACTIVE |
| 14933-6 | Urate [Moles/volume] in Serum or Plasma | ACTIVE |
| 14955-9 | Zinc [Moles/volume] in Serum or Plasma | ACTIVE |
| 14959-1 | Microalbumin/Creatinine [Mass Ratio] in Urine | ACTIVE |
| 15423-7 | Service comment 32 | ACTIVE |
| 17856-6 | Hemoglobin A1c/Hemoglobin.total in Blood by HPLC | ACTIVE |
| 22748-8 | Cholesterol in LDL [Moles/volume] in Serum or Plasma | ACTIVE |
| 24108-3 | Cancer Ag 19-9 [Units/volume] in Serum or Plasma | ACTIVE |
| 26484-6 | Monocytes [#/volume] in Blood | ACTIVE |
| 26485-3 | Monocytes/Leukocytes in Blood | ACTIVE |
| 29265-6 | Calcium [Moles/volume] corrected for albumin in Serum or Plasma | ACTIVE |
| 29463-7 | Body weight | ACTIVE |
| 30313-1 | Hemoglobin [Mass/volume] in Arterial blood | ACTIVE |
| 32294-1 | Albumin/Creatinine [Ratio] in Urine | ACTIVE |
| 32309-7 | Cholesterol.total/Cholesterol in HDL [Molar ratio] in Serum or Plasma | ACTIVE |
| 32343-6 | Urate [Moles/volume] in Specimen | ACTIVE |
| 33914-3 | Glomerular filtration rate [Volume Rate/Area] in Serum or Plasma by Creatinine-based formula (MDRD)/1.73 sq M | DISCOURAGED |
| 38445-3 | Calprotectin [Mass/mass] in Stool | ACTIVE |
| 39469-2 | Cholesterol in LDL [Moles/volume] in Serum or Plasma by calculation | ACTIVE |
| 43396-1 | Cholesterol non HDL [Mass/volume] in Serum or Plasma | ACTIVE |
| 50210-4 | Glomerular filtration rate [Volume Rate/Area] in Serum, Plasma or Blood by Cystatin C-based formula/1.73 sq M | ACTIVE |
| 59261-8 | Hemoglobin A1c/Hemoglobin.total standardized per IFCC-RMP for CDT in Blood | ACTIVE |
| 61152-5 | Albumin [Mass/volume] in Serum or Plasma by Bromocresol purple (BCP) dye binding method | ACTIVE |
| 62238-1 | Glomerular filtration rate [Volume Rate/Area] in Serum, Plasma or Blood by Creatinine-based formula (CKD-EPI)/1.73 sq M | ACTIVE |
| 70204-3 | Cholesterol non HDL [Moles/volume] in Serum or Plasma | ACTIVE |
| 72160-5 | Holo-transcobalamin II [Moles/volume] in Serum | ACTIVE |
| 98488-0 | Liver fibrosis score in Serum Calculated by FIB4 | ACTIVE |
| 98491-4 | Liver fibrosis score panel by Calculated by FIB4 | ACTIVE |
