# Leak examples from the corpus

Five real files from the survey (2026-11-28 run). Each one was downloaded from a public .gov / .edu site.
You can reproduce each listing with `python analysis/show_leaks.py <file>`.

## 1. Word comment that names a reviewer and their Windows account (NIH form, via iit.edu)

`https://webmaster.iit.edu/files/osrp/rppr-other-support-sample.docx`

The comment itself is harmless (a link to instructions), but Word also stores who wrote it in `word/people.xml`:

```
core.xml:lastModifiedBy = Robert Lapointe
app.xml:Company         = DHHS/PHS/NIH
word:comment_authors    = Robert Lapointe
word:person#0           = Robert Lapointe (S-1-5-21-2657403068-3645097369-1916494525-10832)
```

The `S-1-5-21-...` value is the person's Windows security ID (SID) in the NIH domain.
The same name and SID appear in two other NIH forms in the corpus.

## 2. Spreadsheet with hidden and "very hidden" sheets plus an internal print server (WA Dept. of Enterprise Services)

`https://des.wa.gov/sites/default/files/2022-06/2021DES-FleetUtilizationReportData.xlsx`

```
excel_hidden_sheets: 3        TripUsage, TripPool, NoUsage
excel_very_hidden_sheets: 5   UsageData, MileageRateYear, TripRates, reference, Account
excel_hidden_rows: 35114
excel_pivot_caches: 13
core.xml:creator        = Bagnall, David (DES)
core.xml:lastModifiedBy = Pretty, Jon (DES)
printer#0               = \\DESapOLY3012\FollowMe-Print
```

"Very hidden" sheets can't be unhidden from Excel's menu, so a reader never sees them, but the data is all still in the file.
The pivot caches hold copies of the source data. The printer path gives an internal server name.
The file's links also contain email addresses of contacts at other state agencies.

## 3. Printer with a private IP address (USDA Agricultural Marketing Service)

`https://www.ams.usda.gov/sites/default/files/media/VealHistory.xlsx`

```
core.xml:lastModifiedBy = Griffith, Pat - AMS
app.xml:Company         = USDA, AMS, LS
printer#1               = hp LaserJet 4250 (172.20.2.244
```

The printer settings give the model and internal network address of an office printer.

## 4. Windows username in the attached-template path (NC State grad school template)

`https://grad.ncsu.edu/wp-content/uploads/2018/01/ETD-Template-Microsoft-Word-Page-Number-Bottom.docx`

```
core.xml:creator        = Skyler Bunn
core.xml:lastModifiedBy = Jessica Whittier
app.xml:Company         = Network and Client Services
word:attached_template  = file:///C:\Users\srbunn\Downloads\etd-template1%20(1).dotx
```

The path shows the author's Windows login (`srbunn`) and that the template came from their Downloads folder.

## 5. Photo with GPS position and camera serial number inside a PDF (Air University Press book)

`https://www.airuniversity.af.edu/Portals/10/AUPress/Books/B_0153_Ennels_Cradle_of_Airpower.pdf`

```
image#5:xmp:tiff:Model         = NIKON D7100
image#5:xmp:aux:SerialNumber   = 2645799
image#5:xmp:exif:GPSLatitude   = 32,24.376N
image#5:xmp:exif:GPSLongitude  = 86,22.6814W
image#5:xmp:exif:GPSTimeStamp  = 2016-09-09T20:58:57Z
image#6:xmp:Iptc4xmpCore:CiEmailWork = william.blankenship.5@us.af.mil
```

InDesign kept each photo's original XMP when it placed the image.
That includes where and when the photo was taken (Maxwell AFB, Alabama), the camera's serial number, and the photographer's work email.
