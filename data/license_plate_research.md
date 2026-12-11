# State-by-state license plate research and implementation

Reviewed October 26, 2026. Target hotel scenario: calendar year 2025.

All 50 states and D.C. were reviewed individually. The state-specific collector observation pages that were read are linked in the Sources column. Issuing-authority pages, manuals, and announcements were also consulted where available; the table separates those references from the collector records. An official page may establish the plate family or transition date without publishing the entire serial algorithm. Position rules and series history are therefore sourced separately where needed.

## Implementation scope

Generate synthetic numbers in selected ordinary passenger plate families that could be used during 2025. Retained earlier families are used where a midyear transition would otherwise require changing a profile’s plate across reports (for example Maine and Montana). These are format-compatible synthetic numbers, not records of actual assigned numbers. No real plate-to-owner lookup was performed.

The exact position pools, special county rules, numeric exclusions, and sources are in `database/license_plate_rules_2025.json` and `database/license_plates.py`. Earlier series and conservative letter subsets are sometimes sampled intentionally; these sampling restrictions do not mean other characters are forbidden by the state. The validator checks this selected generation domain, not every valid plate a state could issue.

County-coded plates use real county codes or documented county allocations. County and renewal month are sampled as fictional registration attributes, independently of home city and hotel dates. The user’s Ohio-versus-profile-state selection is preserved. The output provenance identifies the sampled county/month where applicable. Matching home-city counties was not part of the requested state-format rule.

## Reviewed rules

| State | Selected example layout | Implementation and historical notes | Sources |
|---|---|---|---|
| Alaska (AK) | `ABC 123` | Flag passenger series; sample established G/H prefixes and numbers 100–999. | [Government reference](https://dmv.alaska.gov/vehicle-services/license-plates/)<br>[State observation record](https://www.licenseplates.cc/AK) |
| Alabama (AL) | `1A12345 / 12A1234` | County code 1–67, A series, numeric subset of the seven-character county sequence; variable suffix width. County is sampled independently of address. | [Government reference](https://www.revenue.alabama.gov/motor-vehicle/license-plate-and-registration-information/)<br>[State observation record](https://www.licenseplates.cc/AL) |
| Arkansas (AR) | `ABC 12D` | 2021 passenger layout; A-prefix subset. | [State observation record](https://www.licenseplates.cc/AR) |
| Arizona (AZ) | `ABA1BC` | 2021 six-character mixed sequence; fourth position numeric; I/O/Q/U excluded. Sample early third-position A, final A/B subset. | [Government reference](https://azdot.gov/news/your-eyes-dont-deceive-you-new-license-plate-numbers-are-different)<br>[State observation record](https://www.licenseplates.cc/AZ)<br>[Numbering analysis](https://www.licenseplates.cc/arizona.php) |
| California (CA) | `1ABC123` | Pre-2026 seven-character passenger format; I/O/Q allowed only in middle letter. Sample 6–8 first digits. | [Government reference](https://www.dmv.ca.gov/portal/handbook/vehicle-industry-registration-procedures-manual-2/special-plates/personalized-configurations-mandatory-refusal/)<br>[State observation record](https://www.licenseplates.cc/CA) |
| Colorado (CO) | `ABC-D12` | 2018 all-purpose layout, all letters available; sampled earlier prefix block. | [Government reference](https://dmv.colorado.gov/standard-license-plates)<br>[State observation record](https://www.licenseplates.cc/CO) |
| Connecticut (CT) | `AB-12345` | 2015 passenger layout; I/O/Q omitted; sampled A/B prefix block. | [Government reference](https://portal.ct.gov/dmv/vehicle-services/get-vanity-special-plates)<br>[State observation record](https://www.licenseplates.cc/CT) |
| District of Columbia (DC) | `AB 1234` | Two letters and four digits; sampled established F/G/H block. | [State observation record](https://www.licenseplates.cc/DC) |
| Delaware (DE) | `123456` | Passenger numbers range 1–999999; sample six-digit numbers without a leading zero. | [State observation record](https://www.licenseplates.cc/DE) |
| Florida (FL) | `ABC D12` | Sunshine State layout in use 2009–2025; omit O. Sample established A–D prefixes. | [Government reference](https://www.flhsmv.gov/motor-vehicles-tags-titles/license-plates-registration/)<br>[State observation record](https://www.licenseplates.cc/FL) |
| Georgia (GA) | `ABC1234` | 2012 passenger layout; sample C-series with a conservative I/O-free letter subset. Do not use the new 2026 six-character series. | [Government reference](https://dor.georgia.gov/georgia-standard-license-plate-designs)<br>[State observation record](https://www.licenseplates.cc/GA) |
| Hawaii (HI) | `ABC 123` | County-specific passenger prefix subsets: Hawaii HAA–HMZ; Honolulu N-series (no A/E/U in second position); Maui L-series; Kauai KA–KD. No I/O/Q. Issuing county sampled independently of home city. | [Government reference](https://hidot.hawaii.gov/highways/motorcycle/motor-vehicle-registration/)<br>[State observation record](https://www.licenseplates.cc/HI) |
| Iowa (IA) | `ABC 123` | 2018 series; sampled H/J/K prefixes and conservative I/O/Q-free subset. | [Government reference](https://iowadot.gov/registration-plates/license-plates)<br>[State observation record](https://www.licenseplates.cc/IA) |
| Idaho (ID) | `1A 1234U` | County designator plus four digits and U: numeric subset of the 2020 mixed series. County sampled independently. | [State observation record](https://www.licenseplates.cc/ID) |
| Illinois (IL) | `AB 12345` | 2017 passenger series; sample earlier prefixes, five-digit numeric component at least 01000. Conservative I/O/Q-free sample. | [Government reference](https://www.ilsos.gov/content/dam/publications/pdf_publications/vsd934.pdf)<br>[State observation record](https://www.licenseplates.cc/IL) |
| Indiana (IN) | `123ABC` | Passenger 3-digit/3-letter option. First letter excludes I/O and unobserved X; other letter positions permit all letters. | [Government reference](https://www.in.gov/bmv/files/PLP_Quick_Reference_for_Customers.pdf)<br>[State observation record](https://www.licenseplates.cc/IN) |
| Kansas (KS) | `1234ABC` | Seven-character sequence introduced in 2024; sample early A[B–E] suffixes. Conservative I/O/Q-free last letter. | [Government reference](https://www.ksrevenue.gov/dovnewplate.html)<br>[State observation record](https://www.licenseplates.cc/KS) |
| Kentucky (KY) | `A1B234` | 2020 A0A000 layout; omit I/O/Q/U; sample earlier prefixes. | [Government reference](https://www.kentucky.gov/Pages/Activity-stream.aspx?n=DepartmentofTransportation&prId=134)<br>[State observation record](https://www.licenseplates.cc/KY) |
| Louisiana (LA) | `123 ABC` | Pelican number-first layout, pre-2025 suffix subset; older Pelican plates remain compatible with the scenario. | [Government reference](https://expresslane.dps.louisiana.gov/plate/plate.aspx)<br>[State observation record](https://www.licenseplates.cc/LA) |
| Massachusetts (MA) | `1ABC 23` | 2018-era 0AAA00 layout; final digit is expiry month (0=October, 1–9=Jan–Sep). Conservative I/O/Q/U-free subset. | [Government reference](https://www.mass.gov/doc/passenger-plates-manual-0/download)<br>[State observation record](https://www.licenseplates.cc/MA) |
| Maryland (MD) | `1AB2345` | 2016 series; no I/O/Q/U; first digit nonzero, sample earlier C/D letter block. | [Government reference](https://egov.maryland.gov/mva/idvr/support/userguide)<br>[State observation record](https://www.licenseplates.cc/MD) |
| Maine (ME) | `1234 AB` | Chickadee-era four-digit/two-letter layout, valid during 2025 and retainable on replacement plates. Exclude problematic suffixes through selected R/S/T/V/W/X blocks and I/O-free final letter; new Pine Tree numbers begin May 2025. | [Government reference](https://www1.maine.gov/sos/bmv/vehicles/pine-tree-plate)<br>[State observation record](https://www.licenseplates.cc/ME) |
| Michigan (MI) | `ABC 1234` | Pure Michigan standard 2013 series; sample D prefix and conservative I/O/Q-free subset. | [State observation record](https://www.licenseplates.cc/MI) |
| Minnesota (MN) | `ABC 123` | Current prefix layout; sample earlier over-the-counter prefixes, conservative I/O/Q-free subset. | [State observation record](https://www.licenseplates.cc/MN) |
| Missouri (MO) | `AB1 C2D` | 2018 passenger format; first letter tied to one of 12 renewal months. Digits at positions 3 and 5 jointly range 01–99; O excluded, I/Q also omitted in the sampling subset. | [Government reference](https://dor.mo.gov/motor-vehicle/titling-registration/about-license-plates.html)<br>[State observation record](https://www.licenseplates.cc/MO) |
| Mississippi (MS) | `ABC 123` | 2024 county allocation: selected documented county ranges (Adams AD, Amite AM, Benton BE, Clay CY, Clarke CK, Leake LJ). No O and no numeric 666. County sampled independently of home city. | [Government reference](https://www.dor.ms.gov/news/design-chosen-2024-mississippi-license-plate)<br>[State observation record](https://www.licenseplates.cc/MS) |
| Montana (MT) | `1-12345A / 12-1234A` | 2010 passenger sequence, retained during 2025. County 1–56; suffix width depends on county code length. Use A suffix numeric subset. Avoid May-2025-only new layout because profiles are reused all year. | [Government reference](https://mvdmt.gov/license-plate-information/standard-license-plates/)<br>[State observation record](https://www.licenseplates.cc/MT) |
| North Carolina (NC) | `ABC-1234` | First in Flight layout; omit G/I/O/Q/U; sample earlier prefixes and numbers 1001–9999. | [State observation record](https://www.licenseplates.cc/NC) |
| North Dakota (ND) | `123 ABC` | Number-first Badlands layout; sampled A–D suffix block and conservative I/O/Q-free subset. | [Government reference](https://www.dot.nd.gov/motor-vehicle/license-plates)<br>[State observation record](https://www.licenseplates.cc/ND) |
| Nebraska (NE) | `1-A1234 / 12-A123` | County-coded 2023 layout; counties 1/2/59 instead use metro ABC123. For county plates use A–C and width based on code length. | [Government reference](https://www.nebraskalegislature.gov/laws/statutes.php?print=true&statute=60-370)<br>[State observation record](https://www.licenseplates.cc/NE) |
| New Hampshire (NH) | `123 4567` | Seven digits on 1999 base; sample established one-to-four-million range. | [Government reference](https://gc.nh.gov/rules/state_agencies/saf-c500.html)<br>[State observation record](https://www.licenseplates.cc/NH) |
| New Jersey (NJ) | `A12-BCD` | 2010 A10AAA layout; 10–99 numeric component, no I/O/Q; sample established suffix blocks. | [Government reference](https://www.nj.gov/mvc/vehicles/standplates.htm)<br>[State observation record](https://www.licenseplates.cc/NJ) |
| New Mexico (NM) | `ABC 123` | Turquoise passenger option, established M/N prefixes; exclude E/I/O/U/Q/V. | [Government reference](https://www.mvd.newmexico.gov/vehicles/license-plates/)<br>[State observation record](https://www.licenseplates.cc/NM) |
| Nevada (NV) | `123-4A5` | 2016 Home Means Nevada counter series, digit at position 4 after separator; sample A–D in only letter position. Collector documents exact 123-4A5 layout; official overview also lists older 123-A45. | [Government reference](https://dmv.nv.gov/platesmain.htm)<br>[State observation record](https://www.licenseplates.cc/NV) |
| New York (NY) | `ABC-1234` | Retained Empire Gold-era passenger layout; sample G/H/J prefixes, conservative I/O/Q-free subset. Avoid recalled/unissued KC ranges. | [State observation record](https://www.licenseplates.cc/NY) |
| Ohio (OH) | `ABC 1234` | Established Ohio Pride G/H passenger prefixes valid in 2025. I/O only in second letter; Q allowed second/third. Numeric component 1000–9999. | [Government reference](https://ohiobmv.gov/vr-sp-geninfo.aspx)<br>[State observation record](https://www.licenseplates.cc/OH) |
| Oklahoma (OK) | `ABC 123` | Passenger prefix layout; sampled P-series on Scissortail/Iconic bases. Conservative I/O/Q-free subset. | [Government reference](https://oklahoma.gov/ltgovpinnell/newsroom/2024/august/lt--governor-pinnell-and-service-oklahoma-announce-new-license-p.html)<br>[State observation record](https://www.licenseplates.cc/OK) |
| Oregon (OR) | `123 ABC` | Tree base number-first series since 2004; sampled established suffix blocks with conservative I/O/Q-free subset. | [Government reference](https://www.oregon.gov/ODOT/Forms/DMV/6726.pdf)<br>[State observation record](https://www.licenseplates.cc/OR) |
| Pennsylvania (PA) | `ABC-1234` | Retained visitPA layout; I/O/Q/U excluded throughout; A/E also excluded in middle letter. | [Government reference](https://www.pa.gov/agencies/dmv/vehicle-services/registration-plates/standard-issue-registration-plate)<br>[State observation record](https://www.licenseplates.cc/PA) |
| Rhode Island (RI) | `1AB 234` | 2023 passenger layout; sample 1-prefix and conservative I/O/Q/U-free letter subset. | [Government reference](https://dmv.ri.gov/registrations-plates-titles/license-plates/plate-types)<br>[State observation record](https://www.licenseplates.cc/RI) |
| South Carolina (SC) | `ABC 123` | Retained 2016 passenger layout; pre-2025 issued block; mail-out number-first plates also exist but are outside this selected family. | [Government reference](https://dmv.sc.gov/Vehicle-Owners/Registration/License-Plates)<br>[State observation record](https://www.licenseplates.cc/SC) |
| South Dakota (SD) | `1AB 123 / 12A 123` | Selected 2023 county layouts using documented county blocks: Minnehaha 1FE–1FZ; Gregory 30S; Harding 35H. County sampled independently. | [Government reference](https://dor.sd.gov/individuals/motor-vehicle/all-vehicles-title-fees-registration/)<br>[State observation record](https://www.licenseplates.cc/SD) |
| Tennessee (TN) | `ABC 1234` | 2022 standard letters-first series. Exclude vowels and Y; sample B prefix. | [Government reference](https://www.tn.gov/revenue/title-and-registration/license-plates/additional-license-plate-information/standard-plate-faq.html)<br>[State observation record](https://www.licenseplates.cc/TN) |
| Texas (TX) | `ABC-1234` | Texas Classic 2012 series; vowels/Q excluded, sampled established M–T block. | [Government reference](https://www.txdmv.gov/motorists/license-plates)<br>[State observation record](https://www.licenseplates.cc/TX) |
| Utah (UT) | `A12 3BC` | Skier passenger family; A plus three digits and two letters; sampled conservative I/O/Q-free subset. Dormant A-series numbers reused in 2025. | [Government reference](https://dmv.utah.gov/plates/license-plates/)<br>[State observation record](https://www.licenseplates.cc/UT) |
| Virginia (VA) | `ABC-1234` | Lovers passenger family; no I/O/Q; established T/U/V prefixes. | [Government reference](https://www.dmv.virginia.gov/news/media)<br>[State observation record](https://www.licenseplates.cc/VA) |
| Vermont (VT) | `ABC 123` | Passenger layout; omit I/J/O/Q, U/V/Z are permitted since late 2023. Sample established prefixes. | [Government reference](https://dmv.vermont.gov/registrations/license-plates)<br>[State observation record](https://www.licenseplates.cc/VT) |
| Washington (WA) | `ABC1234` | 2009 seven-character passenger series; I/O/Q excluded in third letter only. Sample established A/B prefixes. | [Government reference](https://wsp.wa.gov/wp-content/uploads/2026/02/Washington-DOL-License-Plates.pdf)<br>[State observation record](https://www.licenseplates.cc/WA) |
| Wisconsin (WI) | `ABC-1234` | 2017 seven-character A-series; no I/O/Q. B series begins February 2025, so A avoids later-year dependency. | [Government reference](https://wisconsindot.gov/Pages/about-wisdot/newsroom/news-rel/020625bplate.aspx)<br>[State observation record](https://www.licenseplates.cc/WI) |
| West Virginia (WV) | `1AB 234` | Retained 1995-base six-character month-coded format: 1–9=Jan–Sep, O/N/D=Oct–Dec. Sample B–H second letter to avoid October OM/ON/OS exceptions. | [Government reference](https://transportation.wv.gov/DMV/DMVFormSearch/PLATE-POSTERS.pdf)<br>[State observation record](https://www.licenseplates.cc/WV) |
| Wyoming (WY) | `1P1234 / 12P1234` | 2025 series: real county code 1–23 plus passenger class P and numeric subset 1000–1999. No dash in stored identifier. | [Government reference](https://www.uwyo.edu/transportation/parking/license-plate-format.html)<br>[State observation record](https://www.licenseplates.cc/WY) |

## Validation and live update

- All 410 car profiles received replacement plate values; all 90 non-car profiles retain null plates.
- All 44 states/jurisdictions represented in the live car pool are covered; the generator supports all 51.
- Zero duplicate state/plate pairs, zero failures against the selected rules, zero non-plate profile changes.
- 51,000 deterministic generation checks (1,000 per jurisdiction), specific positive and negative format cases, and profile order/uniqueness checks passed.
- Full hotel completeness audit rerun; live data equals the JSONL export.
- Original approximate plate values are preserved in `output/hotel_universe/profiles_before_plate_rules_v2.jsonl`.
- Rule version: `2025-state-rules-v2`; plate seed: `2026102604`. Passport seed and dates are unchanged.

## Files

- `database/license_plates.py`: generation and selected-domain validation.
- `database/license_plate_rules_2025.json`: state rules and source links.
- `database/reimplement_license_plates.py`: transactional migration of existing profiles.
- `database/complete_hotel_profiles.py`: fresh profile build integration.
- `database/test_license_plates.py`: reproducible checks.
- `output/hotel_universe/license_plate_generation.json`: per-profile rule version and county/month context.
- `output/hotel_universe/completeness/license_plate_audit.json`: saved migration checks.

Run checks: `python database/test_license_plates.py`.
