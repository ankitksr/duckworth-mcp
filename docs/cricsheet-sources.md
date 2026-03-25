# Cricsheet Data Sources

Inventory of all downloadable Cricsheet ZIP archives and their integration status
in duckworth-mcp. All files available at `https://cricsheet.org/downloads/`.

Last reviewed: 2026-03-14

## Currently Ingested

| ZIP | Format | Description |
|-----|--------|-------------|
| `tests_male_json.zip` | Test (M) | Men's Test matches |
| `odis_male_json.zip` | ODI (M) | Men's One-Day Internationals |
| `t20s_male_json.zip` | T20I (M) | Men's T20 Internationals |
| `tests_female_json.zip` | Test (F) | Women's Test matches |
| `odis_female_json.zip` | ODI (F) | Women's One-Day Internationals |
| `t20s_female_json.zip` | T20I (F) | Women's T20 Internationals |

## Available — Domestic Leagues (not yet ingested)

### Men's T20 Leagues

| ZIP | Code | Competition | Country |
|-----|------|-------------|---------|
| `ipl_json.zip` | IPL | Indian Premier League | India |
| `bbl_json.zip` | BBL | Big Bash League | Australia |
| `psl_json.zip` | PSL | Pakistan Super League | Pakistan |
| `cpl_json.zip` | CPL | Caribbean Premier League | West Indies |
| `hnd_json.zip` | HND | The Hundred | England |
| `sat_json.zip` | SAT | SA20 | South Africa |
| `ilt_json.zip` | ILT | International League T20 | UAE |
| `ntb_json.zip` | NTB | T20 Blast | England |
| `lpl_json.zip` | LPL | Lanka Premier League | Sri Lanka |
| `bpl_json.zip` | BPL | Bangladesh Premier League | Bangladesh |
| `mlc_json.zip` | MLC | Major League Cricket | USA |
| `msl_json.zip` | MSL | Mzansi Super League | South Africa |
| `npl_json.zip` | NPL | Nepal Premier League | Nepal |
| `sma_json.zip` | SMA | Syed Mushtaq Ali Trophy | India |
| `ctc_json.zip` | CTC | CSA T20 Challenge | South Africa |
| `ssm_json.zip` | SSM | Super Smash | New Zealand |

### Women's Leagues

| ZIP | Code | Competition | Country |
|-----|------|-------------|---------|
| `wbb_json.zip` | WBB | Women's Big Bash League | Australia |
| `wpl_json.zip` | WPL | Women's Premier League | India |
| `wcl_json.zip` | WCL | Women's Caribbean Premier League | West Indies |
| `wtb_json.zip` | WTB | Women's T20 Blast | England |
| `wtc_json.zip` | WTC | Women's T20 Challenge | India |
| `blz_json.zip` | BLZ | T20 Blaze | New Zealand |
| `wsl_json.zip` | WSL | Women's Cricket Super League | England |
| `frb_json.zip` | FRB | FairBreak Invitational | International |
| `cec_json.zip` | CEC | Charlotte Edwards Cup | England |
| `wod_json.zip` | WOD | ECB Women's One-Day Cup | England |

### First-Class / List-A Domestic

| ZIP | Code | Competition | Country |
|-----|------|-------------|---------|
| `ssh_json.zip` | SSH | Sheffield Shield | Australia |
| `cch_json.zip` | CCH | County Championship | England |
| `pks_json.zip` | PKS | Plunket Shield | New Zealand |
| `bwt_json.zip` | BWT | Bob Willis Trophy | England |
| `rhf_json.zip` | RHF | Rachael Heyhoe Flint Trophy | England |
| `odc_json.zip` | ODC | One-Day Cup | Australia |
| `rlc_json.zip` | RLC | One-Day Cup | England |
| `sft_json.zip` | SFT | Super 50 | West Indies |
| `ipo_json.zip` | IPO | Ireland Inter-Provincial LOC | Ireland |
| `ipt_json.zip` | IPT | Ireland Inter-Provincial T20 | Ireland |
| `mcl_json.zip` | MCL | Major Clubs LO Tournament | Sri Lanka |
| `mct_json.zip` | MCT | Major Clubs T20 Tournament | Sri Lanka |
| `mlt_json.zip` | MLT | Major League Tournament | Sri Lanka |

## Available — Aggregate / Subset ZIPs (overlapping data, not needed)

These contain subsets or aggregates of the above — no unique data:

- **By year**: `2001_json.zip` … `2026_json.zip`
- **By country**: `india_json.zip`, `australia_json.zip`, etc. (100+ countries)
- **By club/franchise**: `chennai_super_kings_json.zip`, etc. (200+ teams)
- **ICC events**: `icc_mens_cricket_world_cup_json.zip`, etc.
- **Recent**: `recently_added_7_json.zip`, `recently_played_7_json.zip`, etc.
- **All matches**: `all_json.zip` (21,332 matches)

## Notes

- All ZIPs available in both JSON (`_json.zip`) and YAML (`.zip`) formats.
  duckworth-mcp uses JSON exclusively.
- Cricsheet notes 366 matches are withheld related to Afghanistan participation
  restrictions.
- Domestic match types: T20 leagues use `match_type: "T20"`, first-class uses
  `"MDM"`, list-A uses `"ODM"`. These differ from international types
  (`"T20I"`, `"Test"`, `"ODI"`).
- The parser is format-agnostic — all Cricsheet JSONs share the same schema.
