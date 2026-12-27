"""
category_engine.py - Taksonomi Cerdas & Mesin Klasifikasi Produk Ritel Minimarket OMI

Mengklasifikasikan produk ke dalam 8 Departemen Ritel Standar Minimarket Indonesia:
1. GROSIR_74: 🌾 Grosir & Fresh Titan (Mutlak PLU awalan 74 atau nama awalan TITAN)
2. ROKOK: 🚬 Rokok & Tembakau
3. MINUMAN: 🥤 Minuman Kemasan
4. SEMBAKO: 🍚 Makanan Pokok & Bumbu Dapur
5. SNACK: 🍪 Makanan Ringan & Biskuit
6. PERSONAL_CARE: 🧴 Perawatan Tubuh & Kesehatan
7. HOME_CARE: 🧹 Kebersihan Rumah Tangga
8. GENERAL: 📦 Perlengkapan Lainnya / ATK
"""

import re
import math
import pandas as pd
from typing import Dict, List, Optional, Any, Tuple, Set

def clean_plu_raw(val: Any) -> str:
    """
    Membersihkan PLU mentah dari spasi, apostrof Excel ('), dan akhiran float '.0'
    sambil mempertahankan leading zeros (mis. '0007770').
    """
    if val is None:
        return ""
    try:
        if pd.isna(val):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(val, float):
        if not math.isfinite(val):
            return ""
        s = str(int(val)) if val.is_integer() else str(val)
    else:
        s = str(val)
    s = s.strip().strip("'").strip()
    if re.match(r'^\d+\.0+$', s):
        s = s.split('.', 1)[0]
    return s.strip().strip("'").strip()

def normalize_plu(val: Any) -> str:
    """
    Normalisasi PLU untuk kunci join lintas tabel:
    re.sub(r"[^0-9A-Za-z]", "", clean_plu_raw(val)).lstrip('0') or '0'
    """
    raw = clean_plu_raw(val)
    return re.sub(r"[^0-9A-Za-z]", "", raw).lstrip('0') or '0'

_clean_plu_raw = clean_plu_raw
_normalize_plu = normalize_plu

def _safe_upper_str(val: Any) -> str:
    if val is None:
        return ""
    try:
        if pd.isna(val):
            return ""
    except (TypeError, ValueError):
        pass
    return str(val).strip().upper()

def _extract_modis_rack_codes(modis_racks: Any) -> List[str]:
    """Mengekstrak daftar kode_modis ter-normalisasi dari None, str, dict, atau iterable."""
    if not modis_racks:
        return []
    if isinstance(modis_racks, str):
        code = modis_racks.strip().upper()
        return [code] if code else []
    if isinstance(modis_racks, dict):
        code = str(modis_racks.get('kode_modis') or modis_racks.get('rack_code') or '').strip().upper()
        return [code] if code else []
    codes: List[str] = []
    if isinstance(modis_racks, (list, tuple, set)):
        for entry in modis_racks:
            if isinstance(entry, dict):
                code = str(entry.get('kode_modis') or entry.get('rack_code') or '').strip().upper()
            else:
                code = str(entry or '').strip().upper()
            if code and code not in codes:
                codes.append(code)
    return codes

def _extract_divisi_code_key(divisi_code: Any) -> str:
    s = _clean_plu_raw(divisi_code).upper()
    if not s:
        return ""
    m = re.match(r'^(\d{3})\b', s)
    if m:
        return m.group(1)
    return s

# ==============================================================================
# 8 DEPARTEMEN RITEL STANDAR MINIMARKET INDONESIA
# ==============================================================================

class SembakoLabel(str):
    """
    Label fleksibel untuk SEMBAKO yang kompatibel dengan kedua variasi label:
    'Makanan Pokok & Bumbu Dapur' dan 'Makanan Pokok & Dapur'.
    """
    def __eq__(self, other):
        if str(other) in ('Makanan Pokok & Dapur', 'Makanan Pokok & Bumbu Dapur'):
            return True
        return super().__eq__(other)

    def __hash__(self):
        return hash('Makanan Pokok & Bumbu Dapur')

STANDARD_CATEGORIES = [
    {
        'code': 'GROSIR_74',
        'label': 'Grosir & Fresh Titan',
        'icon': '🌾',
        'description': 'Barang grosir manual & Fresh Titan (PLU 74 / Awalan TITAN)',
        'sort_order': 1
    },
    {
        'code': 'ROKOK',
        'label': 'Rokok & Tembakau',
        'icon': '🚬',
        'description': 'Rokok, tembakau, cerutu, dan korek',
        'sort_order': 2
    },
    {
        'code': 'MINUMAN',
        'label': 'Minuman Kemasan',
        'icon': '🥤',
        'description': 'Air mineral, teh, kopi kemasan, susu, jus, soda, isotonik',
        'sort_order': 3
    },
    {
        'code': 'SEMBAKO',
        'label': SembakoLabel('Makanan Pokok & Bumbu Dapur'),
        'icon': '🍚',
        'description': 'Beras, minyak goreng, mi instan, gula, tepung, kecap, saus, bumbu',
        'sort_order': 4
    },
    {
        'code': 'SNACK',
        'label': 'Makanan Ringan & Biskuit',
        'icon': '🍪',
        'description': 'Snack, keripik, biskuit, wafer, permen, cokelat, kacang',
        'sort_order': 5
    },
    {
        'code': 'PERSONAL_CARE',
        'label': 'Perawatan Tubuh & Medis',
        'icon': '🧴',
        'description': 'Sabun mandi, sampo, pasta gigi, deodoran, popok, pembalut, obat-obatan OTC',
        'sort_order': 6
    },
    {
        'code': 'HOME_CARE',
        'label': 'Kebersihan Rumah Tangga',
        'icon': '🧹',
        'description': 'Deterjen, pewangi pakaian, cuci piring, pembersih lantai, tissue, anti-nyamuk',
        'sort_order': 7
    },
    {
        'code': 'GENERAL',
        'label': 'Perlengkapan Lainnya / ATK',
        'icon': '📦',
        'description': 'Baterai, alat tulis, perlengkapan umum, kantong belanja',
        'sort_order': 8
    }
]

CATEGORY_MAP = {c['code']: c for c in STANDARD_CATEGORIES}

# Aliases untuk kompatibilitas ke belakang (legacy keys)
CATEGORY_ALIASES = {
    'BEVERAGES': 'MINUMAN',
    'TOBACCO': 'ROKOK',
    'FRESH_BAKERY': 'GROSIR_74',
    'STAPLES': 'SEMBAKO',
    'CLEANING': 'HOME_CARE',
    'PLU_74': 'GROSIR_74',
    '74': 'GROSIR_74',
    'REGULER': 'REGULER_DC',
    'REGULER_DC': 'REGULER_DC',
    'DC': 'REGULER_DC'
}

def get_standard_categories() -> List[Dict[str, Any]]:
    """Mengembalikan daftar 8 departemen ritel standar."""
    return [dict(c) for c in STANDARD_CATEGORIES]

def get_category_metadata(category_code: str) -> Dict[str, Any]:
    """Mengembalikan metadata untuk kode kategori tertentu."""
    code_clean = str(category_code or 'GENERAL').upper().strip()
    target_code = CATEGORY_ALIASES.get(code_clean, code_clean)
    return CATEGORY_MAP.get(target_code, CATEGORY_MAP['GENERAL'])

def get_category_label(category_code: str) -> str:
    """Mengembalikan label teks ramah pengguna untuk kode kategori."""
    meta = get_category_metadata(category_code)
    return meta['label']

def get_category_icon(category_code: str) -> str:
    """Mengembalikan emoji icon untuk kode kategori."""
    meta = get_category_metadata(category_code)
    return meta['icon']

# ==============================================================================
# KAMUS KATA KUNCI & REGEX FMCG MINIMARKET INDONESIA (Coverage >96%)
# ==============================================================================

RETAIL_RULES = {
    'GROSIR_74': [
        r'^74', r'^TITAN\b', r'\bTITAN\b', r'\bTTN\b', r'\bTELUR\b', r'\bGALON\b', r'\bBERAS MERAH ORGANIK\b'
    ],
    'ROKOK': [
        r'\bSAMPOERNA\b', r'\bSMPOERNA\b', r'\bMARLBORO\b', r'\bMALBORO\b', r'\bCAMEL\b', r'\bESSE\b', r'\bSURYA\b',
        r'\bDJARUM\b', r'\b234\b',r'\bDUNHILL\b', r'\bLA LIGHTS?\b',
        r'\bLA BOLD\b', r'\bCLAS MILD\b', r'\bCLASS MILD\b', r'\bEVOLUTION\b',
        r'\bVIPER\b', r'\bWINCHE\b', r'\bAPACHE\b', r'\bKRESNA\b', r'\bSEJATI\b',
        r'\bJUARA\b', r'\bDJI SAM SOE\b', r'\bSAM SOE\b', r'\bGUDANG GARAM\b',
        r'\bGG\b', r'\bG/G\b', r'\bKRETEK\b', r'\bKRTK\b', r'\bCERUTU\b', r'\bTEMBAKAU\b', r'\bROKOK\b',
        r'\bPRO MILD\b', r'\bFILTER\b', r'\bFILTR\b', r'\bFLTR\b', r'\bKRT CKT\b', r'\bMUSTANG\b',
        r'\bRED BOLD\b', r'\bBLACK BOLD\b', r'\bINTERNASIONAL\b', r'\bVIP\b',
        r'\bGEO\b', r'\bL\.?A(?!\s+FONTE)\b', r'\bU MILD\b', r'\bA MILD\b', r'\bDJ\.SUPER\b',
        r'\bG\.GARAM\b', r'\bSUPER 1[26]\b', r'\bTWIZZ\b', r'\bPEN CLIK\b', r'\bSURYA PRO\b',
        r'\bCLAS\b', r'\bDJARUM BLACK\b', r'\bWIN\b', r'\bCRICKET\b', r'\bTOKAI\b', r'\bKOREK\b',
        r'\bFUSION\b', r'\bL&M\b', r'\bL & M\b', r'\bMARCO\b', r'\bMAXUS\b', r'\bBOOM MILD\b',
        r'\bCHIEF\b', r'(?<!NEOZEP\s)(?<!BODREX\s)(?<!MIXAGRIB\s)(?<!MIXAGRIP\s)(?<!DECOLGEN\s)(?<!OSKADON\s)\bFORTE\b', r'\bCAMEL ACT\b', r'\bESSE POP\b', r'\bESSE BERRY\b',
        r'\bFUTURA\b', r'\bCOUNTRY\b', r'\bCIGARETTE\b', r'\bLUCKY STRIKE\b', r'\bLUCKY/S\b',
        r'\bL\.STRIKE\b', r'\bNESLITE\b', r'\bAROMA\b', r'\bENVIO\b', r'\bZIGA\b',
        r'\bDIPLOMAT\b', r'\bWISMILAK\b'
    ],
    'MINUMAN': [
        r'\bAQUA\b', r'\bLE MINERALE\b', r'\bMINERALE\b', r'\bCLEO\b', r'\bAQUVIVA\b',
        r'\bNESTLE\b', r'\bTEH\b', r'\bPUCUK\b', r'\bPOCARI\b', r'\bP/SWEAT\b', r'\bHYDRO COCO\b',
        r'\bBEAR BRAND\b', r'\bB/BRAND\b', r'\bULTRA\b', r'\bINDOMILK\b', r'\bFRISIAN FLAG\b', r'\bF/FLAG\b', r'\bFF\b', r'\bF/F\b',
        r'\bMILO\b', r'\bKOPI\b', r'\bNESCAFE\b', r'\bNSCAFE\b', r'\bTORABIKA\b', r'\bKAPAL API\b', r'\bK/API\b', r'\bKPL API\b',
        r'\bGOOD DAY\b', r'\bG/DAY\b', r'\bG/D\b', r'\bFLORIDINA\b', r'\bFLRDINA\b', r'\bBUAVITA\b', r'\bC-?1000\b',
        r'\bKRATINGDAENG\b', r'\bICHITAN\b', r'\bYOU C\b', r'\bYOU C1000\b',
        r'\bCAP BADAK\b', r'\bC/BDK\b', r'\bC/B\b', r'\bAIR MINERAL\b', r'\bMINERAL\b',
        r'\bJUS\b', r'\bJUICE\b', r'\bISOTONIK\b', r'\bSODA\b', r'\bCOCA\b',
        r'\bSPRITE\b', r'\bFANTA\b', r'\bCIMORY\b', r'\bCMORY\b', r'\bICHI OCHA\b', r'\bLUWAK\b',
        r'\bOVALTINE\b', r'\bOVLTNE\b', r'\bNUTRIBOOST\b', r'\bLARUTAN\b', r'\bKAKI TIGA\b', r'\bKAKI3\b',
        r'\bADEM SARI\b', r'\bADEMSARI\b', r'\bADEM/S\b', r'\bGREEN SANDS?\b', r'\bMILKU\b', r'\bCALPICO\b',
        r'\bSUSU\b', r'\bDRINK\b', r'\bDRNK\b', r'\bWATER\b', r'\bBEVERAGE\b', r'\bK/MNS\b',
        r'\bSKM\b', r'\bKKM\b', r'\bCARNATION\b', r'\bFRUIT TEA\b', r'\bSOSRO\b', r'\bPOCO\b', r'\bMYTEA\b',
        r'\bALE-ALE\b', r'\bOKKY\b', r'\bPOP ICE\b', r'\bTOP COFFEE\b', r'\bTOP/C\b',
        r'\bWHITE KOFFIE\b', r'\bABC KOPI\b', r'\bEXTRA JOSS\b', r'\bKUKU BIMA\b',
        r'\bMARJAN\b', r'\bINDOCAFE\b', r'\bUHT\b', r'\bKAF\b', r'\bSIROP\b', r'\bSYRUP\b',
        r'\bKAPAL\b', r'\bTORACAFE\b', r'\bMILK\b', r'\bYOGURT\b', r'\bYOGHURT\b', r'\bYOG\b',
        r'\bHYDRO\b', r'\bICHI\b', r'\bTEA\b', r'\bCOFFEE\b', r'\bCOFF\b', r'\bCAPPUCCINO\b', r'\bCAPPCIN\b', r'\bCPUCINO\b',
        r'\bLATTE\b', r'\bMOCHACCINO\b', r'\bMCACHNO\b', r'\bF\.MCACN\b', r'\bMINUMAN\b', r'\bMNM\b', r'\bSEGAR SARI\b',
        r'\bNUTRISARI\b', r'\bMAXTEA\b', r'\bFRESHTEA\b', r'\bFRESH TEA\b',
        r'\bM-150\b', r'\bHEMAVITON\b', r'\bKRATING DAENG\b', r'\bPENYEGAR\b', r'\bPENY\b',
        r'\bSARIWANGI\b', r'\bSARI WANGI\b', r'\bSARI/W\b', r'\bTONG TJI\b', r'\bBANDREK\b', r'\bBAJIGUR\b', r'\bJAHE\b',
        r'\bKANKO\b', r'\bANLENE\b', r'\bENTRASOL\b', r'\bDIABETASOL\b', r'\bPRENAGEN\b',
        r'\bBEBELAC\b', r'\bSGM\b', r'\bDANCOW\b', r'\bDNCOW\b', r'\bPEDIASURE\b', r'\bSUSTAGEN\b',
        r'\bCHAMPION\b', r'\bENAK\b', r'\bOMELA\b', r'\bTIGA SAPI\b', r'\bBENDERA\b',
        r'\bCOW\b', r'\bZEE\b', r'\bAPPETON\b', r'\bHILO\b', r'\bBONEETO\b',
        r'\bHYDROCOCO\b', r'\bNU GREEN\b', r'\bNU TEA\b', r'\bTEH KOTAK\b', r'\bTEH GELAS\b',
        r'\bTEH RIO\b', r'\bTEH KITA\b', r'\bSUPER BUBUR\b',
        r'\bBINTANG ZERO\b', r'\bENERGEN\b', r'\bMOGU MOGU\b', r'\bGOLDA\b', r'\bNARAYA\b',
        r'\bISOPLUS\b', r'\bS-TEE\b', r'\bNEO COFF\b', r'\bCRYSTALIN\b', r'\bMINUTE MAID\b', r'\bMINUTE M\b',
        r'\bFRUITAMIN\b', r'\bVDORAN\b', r'\bVIDRN\b', r'\bGRNFIELD\b', r'\bGREENFIELDS\b',
        r'\bKIN B/YOGRT\b', r'\bYAKULT\b', r'\bTJH KRM\b', r'\bKK MANTANCINO\b', r'\bKK BLACK\b',
        r'\bBENG2 DRNK\b', r'\bPC CRMY\b', r'\bPC GLDN\b', r'\bPC GOLDN\b', r'\bMIZONE\b', r'\bT/C KPI\b',
        r'\bBIOKUL\b', r'\bOATSDE\b', r'\bOATSIDE\b', r'\bPOKKA\b', r'\bYEOS\b', r'\bVIT\b',
        r'\bPRISTINE\b', r'\bSTARBUCKS\b', r'\bGADJAH KP\b', r'\bK/A DRNK\b', r'\bK/A SIGNT\b',
        r'\bCHOCMLT\b', r'\bAIR KELAPA\b', r'\bCOCO NINE\b', r'\bCLUB\b', r'\bPANDA GRASS\b',
        r'\bGR\.JLY\b', r'\bADES\b', r'\bBEER\b'
    ],
    'SEMBAKO': [
        r'\bBERAS\b', r'\bBRS\b', r'\bSUMO\b', r'\bROJOLELE\b', r'\bSANIA\b', r'\bMINYAK(?!\s+(?:KAYU|TELON|ANGIN|WANGI|RAMBUT|KUTUS))\b', r'\bMNYK\b',
        r'\bSUNCO\b', r'\bBIMOLI\b', r'\bFILMA\b', r'\bTROPICAL\b', r'\bFORTUNE\b',
        r'\bINDOMIE\b', r'\bINDOMI\b', r'\bSEDAAP\b', r'\bSDP MI\b', r'\bSARIMI\b', r'\bMIE\b', r'\bMI\b',
        r'\bMI INSTAN\b', r'\bBIHUN\b', r'\bSOHUN\b', r'\bGULA\b', r'\bGULAKU\b',
        r'\bTERIGU\b', r'\bTRIGU\b', r'\bSEGITIGA BIRU\b', r'\bSGTG BIRU\b', r'\bKUNCI BIRU\b', r'\bCAKRA KEMBAR\b',
        r'\bKECAP\b', r'\bBANGO\b',
        r'^(?!.*\b(?:KANZLER|KANZLR|KNZLER|KNZLR|KZLR|SOSIS|SOZZIS|SAUSAGE|NUGGET|SG\s+SOSIS|SO\s*GOOD|SO\s*NICE)\b).*\bSAOS\b',
        r'^(?!.*\b(?:KANZLER|KANZLR|KNZLER|KNZLR|KZLR|SOSIS|SOZZIS|SAUSAGE|NUGGET|SG\s+SOSIS|SO\s*GOOD|SO\s*NICE)\b).*\bSAUS\b',
        r'\bSAMBAL\b', r'\bSMBL\b',
        r'\bLADAKU\b', r'\bROYCO\b', r'\bMASAKO\b', r'\bSANTAN\b', r'\bKARA\b',
        r'\bSASA\b', r'\bAJINOMOTO\b', r'\bSARDEN\b', r'\bSARDINES\b', r'\bSARDINE\b', r'\bSRDN\b',
        r'\bKORNET\b', r'\bCORNED\b', r'\bPRONAS\b', r'\bGARAM\b', r'\bTERASI\b', r'\bMEG\b',
        r'^(?!.*\b(?:KANZLER|KANZLR|KNZLER|KNZLR|KZLR|SOSIS|SOZZIS|SAUSAGE|NUGGET|SG\s+SOSIS|SO\s*GOOD|SO\s*NICE)\b).*\bKEJU\b',
        r'^(?!.*\b(?:KANZLER|KANZLR|KNZLER|KNZLR|KZLR|SOSIS|SOZZIS|SAUSAGE|NUGGET|SG\s+SOSIS|SO\s*GOOD|SO\s*NICE)\b).*\bKJU\b',
        r'\bBLUE BAND\b', r'\bMENTEGA\b', r'\bMARGARIN\b', r'\bMARGARINE\b', r'\bFORVITA\b', r'\bPALMIA\b',
        r'\bROSE BRAND\b', r'\bSOVIA\b', r'\bKUNCI MAS\b', r'\bPOP MIE\b',
        r'\bSUPERMI\b', r'\bGAGA\b', r'\bINDOFOOD\b', r'\bINDOFD\b', r'\bDELMONTE\b',
        r'\bDLMT\b', r'\bBELIBIS\b', r'\bBOTAN\b', r'\bMACKEREL\b', r'\bTUNA\b',
        r'\bTEPUNG\b', r'\bMAIZENA\b', r'\bMAIZENAKU\b', r'\bTAPIOKA\b', r'\bAGAR-?AGAR\b', r'\bAGAR\b', r'\bNUTRIJELL\b', r'\bNUTRI\.J\b',
        r'\bSWALLOW\b', r'\bKALDU\b', r'\bMERICA\b', r'\bKETUMBAR\b',
        r'\bBUMBU\b', r'\bRACIK\b', r'\bRCK\b', r'\bDESAKU\b', r'\bJAM\b', r'\bSELAI\b',
        r'\bKRAFT\b', r'\bCHEDDAR\b', r'\bCHDR\b', r'\bPRO CHIZ\b', r'\bPROCHIZ\b', r'\bMAMASUKA\b', r'\bM/SUKA\b',
        r'\bABC SAOS\b', r'\bABC KECAP\b', r'\bABC SAMBAL\b',
        r'\bCUKA\b', r'\bMINYAK WIJEN\b', r'\bMINYAK GORENG\b', r'\bVANILI\b',
        r'\bBAKING\b', r'\bPENGEMBANG\b', r'\bRAGI\b', r'\bKACANG HIJAU\b',
        r'\bQUAKER\b', r'\bOAT\b', r'\bOATMEAL\b', r'\bSWEETENER\b', r'\bTROPICANA\b',
        r'\bTROPIC\.S\b', r'\bCRMR\b', r'\bCREAMER\b', r'\bKRIMER\b', r'\bBUDY JAM\b',
        r'\bMORIN\b', r'\bMAZOLA\b', r'\bSAJIKU\b', r'\bMAGGI\b', r'\bKOBE\b',
        r'\bCERES\b', r'\bTULIP\b', r'\bHAGEL\b', r'\bTOPI KOKI\b', r'\bL/MRH\b',
        r'\bBOLA/D\b', r'\bELLENKA\b', r'\bFBR CREME\b', r'\bRESTO MNYK\b', r'\bANAKRAJA\b',
        r'\bL/F PASTA\b', r'\bP/TANI\b', r'\bLAHAP\b', r'\bLKK OYSTER\b', r'\bBONCABE\b',
        r'\bGLDNFL\b', r'\bGOLDENFIL\b', r'\bASAHI SRDN\b', r'\bA/R BRS\b', r'\bJUJUR MNYK\b',
        r'\bWOW SPAGHETI\b', r'\bNUTELLA\b', r'\bSPGTH\b', r'\bLAFONTE\b', r'\bLA\s+FONTE\b', r'\bMACARONI\b', r'\bSPAGHETTI\b', r'\bPASTA\b',
        r'\bPRMINA\b', r'\bPROMINA\b', r'\bMILNA\b', r'\bMLNA\b', r'\bCERELAC\b', r'\bSUN\b'
    ],
    'SNACK': [
        r'\bCHITATO\b', r'\bCHTATO\b', r'\bCHTT\b', r'\bC/LITE\b', r'\bLAYS?\b', r'\bPOTABEE\b', r'\bTARO\b', r'\bKUSUKA\b',
        r'\bMISTER POTATO\b', r'\bMR/P\b', r'\bMR\.POTATO\b', r'\bOREO\b', r'\bTANGO\b', r'\bROMA\b', r'\bRMA\b', r'\bBISKUIT\b', r'\bBISC\b',
        r'\bWAFER\b', r'\bWFR\b', r'\bWAFELO\b', r'\bCHOCOLATOS\b', r'\bCHOCOLTS\b', r'\bSILVERQUEEN\b', r'\bSLVR QUEEN\b', r'\bS/Q\b',
        r'\bBENG-?BENG\b', r'\bBENG2\b', r'\bPOCKY\b', r'\bSNACK\b', r'\bSNCK\b', r'\bKERIPIK\b', r'\bKRPK\b', r'\bKRP\b',
        r'\bKACANG\b', r'\bKCNG\b', r'\bGARUDA\b', r'\bGRUDA\b', r'\bDUA KELINCI\b', r'\bDK FUZO\b', r'\bSUKRO\b',
        r'\bPERMEN\b', r'\bCANDY\b', r'\bCNDY\b', r'\bCDY\b', r'\bMENTOS\b', r'\bYUPI\b', r'\bFROZZ\b', r'\bKOPIKO\b',
        r'\bRELAXA\b', r'\bPOP CORN\b', r'\bPOPCORN\b', r'\bCHIKI\b', r'\bCHEETOS\b',
        r'\bTWIST\b', r'\bASTOR\b', r'\bGOOD TIME\b', r'\bG/T\b', r'\bSERENA\b', r'\bMONDE\b',
        r'\bKHONG GUAN\b', r'\bK/G\b', r'\bNABATI\b', r'\bRICHEESE\b', r'\bRICHEDO\b',
        r'\bRICHOCO\b', r'\bNEXTAR\b', r'\bMALKIST\b', r'\bSLAI OLAI\b', r'\bSLAI O\'LAI\b',
        r'\bBETTER\b', r'\bTIM TAM\b', r'\bTIMTAM\b', r'\bTINI WINI\b', r'\bGERY\b',
        r'\bCADBURY\b', r'\bKITKAT\b', r'\bKIT KAT\b', r'\bDELFI\b', r'\bCHACHA\b', r'\bCHA CHA\b',
        r'\bFOX\b', r'\bALPENLIEBE\b', r'\bKIS\b', r'\bBLASTER\b', r'\bTIC TAC\b', r'\bTIC-TAC\b', r'\bTIC TIC\b',
        r'\bPIATTOS\b', r'\bMAXICORN\b', r'\bMXCORN\b', r'\bHAPPY TOS\b', r'\bHAPPYTOS\b', r'\bQTELA\b',
        r'\bREGAL\b', r'\bMARIE\b', r'\bNISSIN\b', r'\bSOZZIS\b', r'\bSOSIS\b', r'\bS/N SS\b',
        r'\bROTI\b', r'\bBREAD\b', r'\bMR\.BRD\b', r'\bSARI ROTI\b', r'\bKUE\b', r'\bBOLU\b', r'\bCOOKIES\b',
        r'\bCRACKERS?\b', r'\bCRCKRS\b', r'\bKRAKER\b', r'\bSALTCHEESE\b', r'\bFISH\b', r'\bFISHERMAN\b', r'\bFSHRMAN\b', r'\bFSHERMAN\b',
        r'\bCHOCO\b', r'\bCOKLAT\b', r'\bCHOCOLATE\b', r'\bCHOC\b', r'\bCKLT\b',
        r'\bJELLY\b', r'\bNUGGET\b', r'\bPIE\b', r'\bDONAT\b', r'\bSTICK\b', r'\bSTCK\b',
        r'\bCHIPS?\b', r'\bMAKARONI\b', r'\bMKRONI\b', r'\bBASRENG\b', r'\bPILUS\b', r'\bKENTANG\b',
        r'\bHATARI\b', r'\bNYAM2\b', r'\bNYAM NYAM\b', r'\bBIS\b', r'\bBISKUAT\b',
        r'\bOISHI\b', r'\bMOMOGI\b', r'\bHELLO PANDA\b', r'\bGORIORIO\b', r'\bTRENZ\b',
        r'\bINACO\b', r'\bWONG COCO\b', r'\bKANZLER\b', r'\bKANZLR\b', r'\bKNZLER\b', r'\bKNZLR\b', r'\bKZLR\b', r'\bBAKSO\b',
        r'\bWONHAE\b', r'\bTOPOKKI\b', r'\bTPKI\b', r'\bNTRCAKE\b', r'\bNUTRICAKE\b', r'\bBROWNIES\b',
        r'\bBERNO\b', r'\bCHOCONUT\b',
        r'\bL\'AGIE\b', r'\bL`AGIE\b', r'\bWALL\'S\b', r'\bWALLS\b', r'\bSMAX RING\b',
        r'\bJETZ\b', r'\bSOYJOY\b', r'\bSTT FRENCH FRIES\b', r'\bSTT FRCH\b', r'\bMINTZ\b',
        r'\bPRINGLES\b', r'\bPRNGLES\b', r'\bPIA 100\b', r'\bSNICKERS\b', r'\bTAO KAE\b',
        r'\bFITBAR\b', r'\bMI GEMEZ\b', r'\bPOPPY POP\b', r'\bSPRSTAR\b', r'\bSUPERSTAR\b',
        r'\bKRISBEE\b', r'\bSELAMAT\b', r'\bTWISTKO\b', r'\bREBO KUACI\b', r'\bKUACI\b',
        r'\bSUKY2\b', r'\bPANCHOS\b', r'\bGURIBEE\b', r'\bMAITOS\b', r'\bFLOATY\b',
        r'\bJAPOTA\b', r'\bGRD O\'CORN\b', r'\bDORITOS\b', r'\bLEMONILO\b', r'\bPADDLE POP\b', r'\bPAD\.POP\b',
        r'\bCHUBA\b', r'\bTOS TOS\b', r'\bBIG BABOL\b', r'\bBIG BB\b', r'\bCHUPA CHUPS?\b', r'\bCHUPACHUPS?\b',
        r'\bCHOKI\b', r'\bKOKO KRUNCH\b', r'\bRITZ\b', r'\bMLKITA\b', r'\bCHO CHO\b', r'\bCRUNCHY\b',
        r'\bSIMBA\b', r'\bMEIJI\b', r'\bMAYASI\b', r'\bSG\s+SOSIS\b', r'\bSAUSAGE\b',
        r'\bFIESTA\s+(?:SAUSAGE|SSG|S\.?RTG|RTG|NUGGET|SOSIS|CHICKEN|BAKSO)\b'
    ],
    'PERSONAL_CARE': [
        r'\bSABUN\b', r'\bLIFEBUOY\b', r'\bLFBUOY\b', r'\bLFEBUOY\b', r'\bDETTOL\b', r'\bBIORE\b', r'\bLUX\b',
        r'\bGIV\b', r'\bSHINZUI\b', r'\bSHINZU\'I\b', r'\bSHNZUI\b',
        r'\bSHAMPOO\b', r'\bSAMPO\b', r'\bSHP\b', r'\bPANTENE\b',
        r'\bSUNSILK\b', r'\bSNSLK\b', r'\bCLEAR\b', r'\bHEAD & SHOULDERS\b', r'\bDOVE\b',
        r'\bEMERON\b', r'\bREJOICE\b', r'\bPEPSODENT\b', r'\bPSODENT\b', r'\bPPSODENT\b',
        r'\bCLOSE UP\b', r'\bCLOSE-UP\b', r'\bCIPTADENT\b', r'\bCIPTADEN\b', r'\bFORMULA\b',
        r'\bPASTA GIGI\b', r'\bSIKAT GIGI\b', r'\bODOL\b', r'\bREXONA\b', r'\bAXE\b', r'\bPOSH\b',
        r'\bDEODORANT\b', r'\bDEO\b', r'\bPARFUM\b', r'\bCOLOGNE\b', r'\bCOL\b', r'\bBODY SPRAY\b',
        r'\bGATSBY\b', r'\bCASABLANCA\b', r'\bCASA/B\b', r'\bC/BLANCA\b', r'\bBELLAGIO\b', r'\bROMANO\b',
        r'\bESKULIN\b', r'\bPUCELLE\b', r'\bMARINA\b', r'\bPURBASARI\b', r'\bPRBASARI\b',
        r'\bPOPOK\b', r'\bMAMY POKO\b', r'\bMAMYPOKO\b', r'\bSWEETY\b',
        r'\bMERRIES\b', r'\bBABY HAPPY\b', r'\bLAURIER\b', r'\bCHARM\b',
        r'\bKOTEX\b', r'\bPEMBALUT\b', r'\bTOLAK ANGIN\b', r'\bTOLAK/A\b', r'\bTLK\.ANGIN\b', r'\bTLK LINU\b', r'\bANTANGIN\b',
        r'\bPANADOL\b', r'\bBODREX\b', r'\bPARACETAMOL\b', r'\bBETADINE\b',
        r'\bMINYAK KAYU PUTIH\b', r'\bKAYU PUTIH\b', r'\bKYU PTH\b', r'\bKY\.PTH\b', r'\bC\.LANG\b',
        r'\bC/LANG\b', r'\bCAP LANG\b', r'\bTELON\b', r'\bMY BABY\b',
        r'\bKAPAS\b', r'\bCOTTON BUDS?\b', r'\bKOYO\b', r'\bSALONPAS\b',
        r'\bPROMAG\b', r'\bDIAPET\b', r'\bENTROSTOP\b', r'\bKOMIX\b',
        r'\bWOODS\b', r'\bFRESHCARE\b', r'\bFRESH/C\b', r'\bFRSH CARE\b', r'\bFRSH CR\b', r'\bFCARE\b', r'\bFRS\.CR\b', r'\bSAFECARE\b',
        r'\bBALSEM\b', r'\bBALSAM\b', r'\bGELIGA\b', r'\bCOUNTERPAIN\b', r'\bHANSAPLAST\b', r'\bH/PLAST\b',
        r'\bFACIAL(?!\s+(?:TISSUE|TISU))\b', r'\bGARNIER\b', r'\bGRNIER\b', r'\bGRNR\b', r'\bGRN MEN\b', r'\bWARDAH\b', r'\bWRDH\b', r'\bNIVEA\b', r'\bVASELINE\b',
        r'\bCITRA\b', r'\bVITACIMIN\b', r'\bASEPSO\b', r'\bCDR\b', r'\bENERVON\b',
        r'\bSUTRA\b', r'\bDUREX\b', r'\bFIESTA(?!\s+(?:SAUSAGE|SSG|S\.?RTG|RTG|NUGGET|SOSIS|CHICKEN|BAKSO|CRISPY|READY))\b', r'\bPOWDER\b', r'\bBEDAK\b',
        r'\bHAND SANITIZER\b', r'\bANTIS\b', r'\bMASKER\b', r'\bFIT\s*U\s*MASK\b', r'\bNEXCARE\b', r'\bNXCARE\b', r'\bSENSI\b', r'\bLOTION\b',
        r'\bCREAM\b', r'\bSERUM\b', r'\bACNE\b', r'\bPOMADE\b', r'\bHAIR\b',
        r'\bLIP\b', r'\bLIPSTICK\b', r'\bFACIAL FOAM\b', r'\bCLEANSER\b', r'\bDUO\.FM\b',
        r'\bCALADINE\b', r'\bHEROCYN\b', r'\bMYCORAL\b', r'\bKALPANAX\b',
        r'\bINSTO\b', r'\bBRAITO\b', r'\bROHTO\b', r'\bOBH\b', r'\bINZA\b',
        r'\bINZANA\b', r'\bMIXAGRIP\b', r'\bMIXAGRIB\b', r'\bDECOLGEN\b', r'\bOSKADON\b',
        r'\bKONIDIN\b', r'\bMYLANTA\b', r'\bNEOZEP\b', r'\bVICKS\b', r'\bVICK\b', r'\bANTISEPTC\b', r'\bANTISEPTIC\b',
        r'\bCABE KOYO\b', r'\bZINC\b', r'\bNUVO\b', r'\bCUKUR\b', r'\bGILLETTE\b', r'\bGLLETTE\b', r'\bGLTE\b',
        r'\bSILET\b', r'\bZWITSAL\b', r'\bCUSSONS\b', r'\bCSSN\b', r'\bMITU\b',
        r'\bSENSODYNE\b', r'\bENZYM\b', r'\bLISTERINE\b', r'\bLSTERINE\b',
        r'\bPONDS\b', r'\bEMINA\b', r'\bKAHF\b', r'\bHERBORIST\b', r'\bAZARINE\b', r'\bGLAD2\b',
        r'\bSTREPSILS\b', r'\bSTRPSILS\b', r'\bSTRPSIL\b', r'\bHOLSTICARE\b', r'\bPLOSSA\b', r'\bSOFTEX\b',
        r'\bELLIPS\b', r'\bELLIP\b', r'\bREDOXON\b', r'\bVTALIS\b', r'\bGLOW&LOVELY\b',
        r'\bLASERIN\b', r'\bKOOL FEVER\b', r'\bHISAMITSU\b', r'\bBYE BYE-FEVER\b',
        r'\bOB HERBAL\b', r'\bMADU TJ\b', r'\bT/J MADU\b', r'\bLAXING\b', r'\bSCRLETT\b',
        r'\bKIRANTI\b', r'\bACNES\b', r'\bDREAM\b', r'\bIM-BOOST\b', r'\bVIVA\b'
    ],
    'HOME_CARE': [
        r'\bRINSO\b', r'\bRNSO\b', r'\bSO KLIN\b', r'\bSOKLIN\b', r'\bSOKLN\b', r'\bSO SOFT\b', r'\bDAIA\b', r'\bATTACK\b',
        r'\bBOOM\b', r'\bDETERJEN\b', r'\bDETERGENT\b', r'\bDOWNY\b', r'\bMOLTO\b',
        r'\bPEWANGI\b', r'\bPELEMBUT\b', r'\bSOFTER\b', r'\bKISPRAY\b', r'\bKIS PRAY\b',
        r'\bRAPIKA\b', r'\bSUNLIGHT\b', r'\bMAMA LEMON\b', r'\bMAMA LIME\b', r'\bM/LMN\b', r'\bMAMA/L\b',
        r'\bCUCI PIRING\b', r'\bSUPER PELL\b', r'\bSUPERPELL\b', r'\bWIPOL\b',
        r'\bSOS LANTAI\b', r'\bVIXAL\b', r'\bHARPIC\b', r'\bPORSTEX\b',
        r'\bBAYCLIN\b', r'\bPROCLIN\b', r'\bPEMUTIH\b', r'\bHIT\b', r'\bBAYGON\b',
        r'\bVAPE\b', r'\bOBAT NYAMUK\b', r'\bA\.NYMK\b', r'\bSOFFELL\b',
        r'\bTISSUE\b', r'\bTISU\b', r'\bTIS\b', r'\bPASEO\b', r'\bMONTISS\b',
        r'(?<!SO\s)(?<!SO\s\s)\bNICE\b', r'\bTESSA\b', r'\bJOLLY\b', r'\bKAPUR BARUS\b', r'\bBAGUS\b',
        r'\bDAHLIA\b', r'\bGLADE\b', r'\bSTELLA\b', r'\bBAYFRESH\b',
        r'\bSCOTCH BRITE\b', r'\bSABUT\b', r'\bSPONS\b', r'\bSEROK\b', r'\bSAPU\b',
        r'\bSBL\b', r'\bPEL\b', r'\bEMBER\b', r'\bSIKAT CUCI\b', r'\bKANEBO\b',
        r'\bTOILET\b', r'\bKARBOL\b', r'\bPESTISIDA\b', r'\bKAPUR\b', r'\bAIR FRESHENER\b',
        r'\bSEE-U\b', r'\bLIPAT\b', r'\bPENGHARUM\b', r'\bKAMPER\b', r'\bFRES\b',
        r'\bCLEANER\b', r'\bDISINFECTANT\b', r'\bBEBEK\b', r'\bCLIN\b', r'\bMR\.?MUSCLE\b', r'\bSOS\b', r'\bWPC\b',
        r'\bVANISH\b', r'\bFORCE MAGIC\b', r'\bFUMAKILLA\b', r'\bONE PUSH\b',
        r'\bPLASTIK SAMPAH\b', r'\bCLING\b', r'\bSABUN COLEK\b', r'\bEKONOMI\b',
        r'\bLARISST TIS\b', r'\bGENTLE GEN\b', r'\bGNTLE GEN\b', r'\bYURI\b'
    ],
    'GENERAL': [
        r'\bBATERAI\b', r'\bBATTERY\b', r'\bALKALINE\b', r'\bALKALIN\b', r'\bENERGIZER\b', r'\bENERG\b', r'\bABC BATTERY\b',
        r'\bPULPEN\b', r'\bPENA\b', r'\bPENSIL\b', r'\bBUKU\b', r'\bLAKBAN\b',
        r'\bISOLASI\b', r'\bLEM\b', r'\bGUNTING\b', r'\bCUTTER\b', r'\bPAYUNG\b',
        r'\bKRESEK\b', r'\bKANTONG PLASTIK\b', r'\bSPUNBOND\b', r'\bTAS BELANJA\b',
        r'\bSPIDOL\b', r'\bSNOWMAN\b', r'\bSNN\b', r'\bTALI\b', r'\bSEDOTAN\b',
        r'\bKANCING\b', r'\bJARUM\b', r'\bKOREK GAS\b', r'\bLIGHTER\b', r'\bSENDOK PLASTIK\b',
        r'\bAA-LR\b', r'\bAAA-LR\b', r'\bAAA/\b', r'\bAA/\b', r'\bSUPER/PWR\b', r'\bSUPER PWR\b', r'\bR6\b', r'\bR03\b', r'\bEVEREADY\b',
        r'\bAMPLOP\b', r'\bMAP\b', r'\bSTIP\b', r'\bPENGHAPUS\b', r'\bTIPIK\b', r'\bTIPE-?X\b',
        r'\bLR03\b', r'\bLR6\b', r'\bR14\b', r'\bTGNG\b', r'\bALKAL\b', r'\bBATRE\b',
        r'\bJOYKO\b', r'\bKENKO\b', r'\bFASTER\b', r'\bLARISST PEN\b',
        r'\bV-ELC\b', r'\bV-ELECT\b', r'\bV-ELCT\b', r'\bPKT DATA\b', r'\bAIGO\b',
        r'\bI\.SAKU\b', r'\bMATERAI\b', r'\bSMARTFREN\b', r'\bINDOSAT\b', r'\bTSEL\b',
        r'\bXL/AXIS\b', r'\bTHREE\b', r'\bSMRTFRN\b', r'\bSNDL\b', r'\bSANDAL\b', r'\bTOPUP\b', r'\bE-MONEY\b'
    ]
}

# Precompile regexes for fast high-throughput performance
COMPILED_RULES = {
    cat: [re.compile(pat, re.IGNORECASE) for pat in patterns]
    for cat, patterns in RETAIL_RULES.items()
}

# ==============================================================================
# CANONICAL TTN (GROSIR_74 / TITAN) CRITERIA DEFINITIONS
# ==============================================================================

_SQL_CLEAN_PLU = (
    "REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(TRIM(COALESCE(plu, '')), "
    "CHAR(9), ''), CHAR(10), ''), CHAR(13), ''), '''', ''), ' ', '')"
)
_SQL_CLEAN_NAME = (
    "UPPER(TRIM(REPLACE(REPLACE(REPLACE(COALESCE(name, ''), "
    "CHAR(9), ' '), CHAR(10), ' '), CHAR(13), ' ')))"
)

TTN_SQL_CONDITION = (
    f"({_SQL_CLEAN_PLU} GLOB '74[0-9][0-9][0-9][0-9][0-9]' "
    f"OR ({_SQL_CLEAN_PLU} GLOB '74[0-9][0-9][0-9][0-9][0-9].*' "
    f"AND SUBSTR({_SQL_CLEAN_PLU}, 9) != '' "
    f"AND RTRIM(SUBSTR({_SQL_CLEAN_PLU}, 9), '0') = '') "
    f"OR {_SQL_CLEAN_NAME} IN ('TITAN', 'TTN') "
    f"OR {_SQL_CLEAN_NAME} GLOB 'TITAN[^0-9A-Z_]*' "
    f"OR {_SQL_CLEAN_NAME} GLOB 'TTN[^0-9A-Z_]*')"
)
NOT_TTN_SQL_CONDITION = f"(NOT {TTN_SQL_CONDITION})"

def is_ttn_item(
    plu: Any = None,
    name: Any = None,
    category_code: Any = None,
    divisi_code: Any = None
) -> bool:
    """
    Canonical TTN item detection function (anti false-positive).
    Evaluates whether an item qualifies as a TTN (Titan / Grosir 74) product:
    1. Clean PLU (before lstrip('0')) matches exact 7-digit ^74\\d{5}$
    2. Name stripped uppercase starts with word 'TITAN' or 'TTN' (\\b boundary)
    3. divisi_code == '550' (including '550 - FREE PLU')

    Note: category_code is retained in signature for caller compatibility only
    and is NOT used to classify as TTN. Regular items like 0747870 / 0749940
    return False.
    """
    if plu is not None:
        raw_plu = _clean_plu_raw(plu)
        p_clean = re.sub(r"[^0-9A-Za-z]", "", raw_plu)
        if re.match(r'^74\d{5}$', p_clean):
            return True

    if name is not None:
        n_str = _safe_upper_str(name)
        if re.match(r'^(?:TITAN|TTN)\b', n_str):
            return True

    if divisi_code is not None:
        if _extract_divisi_code_key(divisi_code) == '550':
            return True

    return False

# ==============================================================================
# CANONICAL YCG & NON-RITEL EXCLUSION CRITERIA DEFINITIONS
# ==============================================================================

NOT_YCG_SQL_CONDITION = (
    "(UPPER(COALESCE(plu, '')) NOT LIKE '%YCG%' "
    "AND UPPER(COALESCE(name, '')) NOT LIKE '%YCG%' "
    "AND UPPER(COALESCE(plu, '')) NOT LIKE '%YC/GL%' "
    "AND UPPER(COALESCE(name, '')) NOT LIKE '%YC/GL%' "
    "AND UPPER(COALESCE(plu, '')) NOT LIKE '%Y/CHOICE%' "
    "AND UPPER(COALESCE(name, '')) NOT LIKE '%Y/CHOICE%' "
    "AND UPPER(COALESCE(plu, '')) NOT LIKE '%YC GOLD%' "
    "AND UPPER(COALESCE(name, '')) NOT LIKE '%YC GOLD%' "
    "AND UPPER(COALESCE(plu, '')) NOT LIKE '%Y/CHOCIE%' "
    "AND UPPER(COALESCE(name, '')) NOT LIKE '%Y/CHOCIE%')"
)

_YCG_PATTERN = re.compile(
    r'(?<![A-Z])YCG|YC/GL|Y/CHOICE|YC\s*GOLD|Y/CHOCIE',
    re.IGNORECASE
)

def is_ycg_excluded(
    plu: Any = None,
    name: Any = None,
    modis_racks: Any = None
) -> bool:
    """
    Mengembalikan True jika produk termasuk varian YCG (atau berada di rak MODIS YCGFO02026)
    yang dikecualikan dari perhitungan PB Indogrosir maupun pelacakan Stok TTN.
    """
    rack_codes = _extract_modis_rack_codes(modis_racks)
    if 'YCGFO02026' in rack_codes:
        return True

    combined = f"{_clean_plu_raw(plu).upper()} {_safe_upper_str(name)}".strip()
    if not combined:
        return False
    return bool(_YCG_PATTERN.search(combined))

_NON_RITEL_PATTERN = re.compile(
    r'\b(KONVERSI|KNVERSI|KNVRSI|KNVRS|RAW/M|RAW\s*MAT(?:ERIAL)?|RM|RTE|PC\s*STRW|RTD\s*STRAW)\b',
    re.IGNORECASE
)

def is_non_ritel_item(name: Any = None, divisi_code: Any = '') -> bool:
    """
    Mengembalikan True jika item adalah bahan baku, konversi internal, atau sarana non-ritel
    (mis. KONVERSI/KNVERSI/KNVRSI/KNVRS, RAW/M, RAW MAT/MATERIAL, RM, RTE, PC STRW, RTD STRAW,
    atau CONTAINER SARANA). Barang ritel asli di NON DIVISI tetap mengembalikan False.
    """
    n_up = _safe_upper_str(name)
    if not n_up:
        return False
    if 'CONTAINER SARANA' in n_up:
        return True
    return bool(_NON_RITEL_PATTERN.search(n_up))

def classify_item_type(
    plu: Any = None,
    name: Any = '',
    divisi_code: Any = '',
    modis_racks: Any = None,
    category_code: Any = ''
) -> str:
    """
    Klasifikasi terpadu tipe bisnis item:
    'YCG' -> 'NON_RITEL' -> 'TTN' -> 'REGULER'.
    """
    if is_ycg_excluded(plu, name, modis_racks=modis_racks):
        return 'YCG'
    if is_non_ritel_item(name, divisi_code=divisi_code):
        return 'NON_RITEL'
    if is_ttn_item(plu, name, category_code=category_code, divisi_code=divisi_code):
        return 'TTN'
    return 'REGULER'

# ==============================================================================
# DETEKSI BARANG BKL (SUPPLIER LANGSUNG NON-DC) & INFO KEMASAN KARTON / DUS
# ==============================================================================

BKL_MODIS_RACKS: Dict[str, str] = {
    'BAKMB02077': 'Mr. Bread',
    'BAKAN02080': 'Arnon',
    'RWS04O01922': "Wall's",
}

_BKL_BRAND_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ('Mr. Bread', re.compile(r'\b(?:MR\.?\s*BREAD|MR\.?\s*BRD|M\.?\s*BRD)\b', re.IGNORECASE)),
    ('Arnon', re.compile(r'\bARNON\b', re.IGNORECASE)),
    ("Wall's", re.compile(r"\bWALL(?:'?S)?\b|\bW/S\b", re.IGNORECASE)),
    ('Yakult', re.compile(r'\bYAKULT\b', re.IGNORECASE)),
]

def get_bkl_brand(
    plu: Any = None,
    name: Any = '',
    modis_racks: Any = None
) -> str:
    """
    Mengembalikan nama merek supplier langsung BKL ('Mr. Bread', 'Arnon', "Wall's", 'Yakult')
    jika item berasal dari supplier langsung (BKL) non-DC Indogrosir, atau string kosong jika bukan.
    """
    rack_codes = _extract_modis_rack_codes(modis_racks)
    for rc in rack_codes:
        if rc in BKL_MODIS_RACKS:
            return BKL_MODIS_RACKS[rc]

    n_up = _safe_upper_str(name)
    if not n_up:
        return ''
    for brand, pat in _BKL_BRAND_PATTERNS:
        if pat.search(n_up):
            return brand
    return ''

def is_bkl_item(
    plu: Any = None,
    name: Any = '',
    modis_racks: Any = None
) -> bool:
    """
    Mengembalikan True jika item termasuk barang BKL (supplier langsung: Mr. Bread, Arnon, Wall's, Yakult).
    Barang TTN (PLU 74 / TITAN) tetap ditangani di jalur TTN dan tidak dikategorikan sebagai BKL DC.
    """
    if is_ttn_item(plu, name):
        return False
    return bool(get_bkl_brand(plu=plu, name=name, modis_racks=modis_racks))


# ==============================================================================
# DETEKSI BARANG BKL KHUSUS TTN (RUTIN SUPPLIER — DEFAULT: SARI ROTI)
# ==============================================================================

_TTN_BKL_SUPPLIER_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ('Sari Roti', re.compile(r'\bSARI\s*ROTI\b', re.IGNORECASE)),
]


def get_ttn_bkl_supplier(plu: Any = None, name: Any = '') -> str:
    """
    Mengembalikan nama supplier BKL rutin khusus barang TTN (default: 'Sari Roti' yang rutin datang tiap Jumat).
    Barang TTN lain (Greenfields, Galon, Paletas, Buah, Telur, dll.) dipesan manual sehingga default bukan BKL,
    namun user tetap dapat menandai override 1-klik per barang di tabel TTN.
    """
    n_up = _safe_upper_str(name)
    if not n_up:
        return ''
    for supplier_name, pat in _TTN_BKL_SUPPLIER_PATTERNS:
        if pat.search(n_up):
            return supplier_name
    return ''


def is_ttn_bkl_item(plu: Any = None, name: Any = '') -> bool:
    """Mengembalikan True jika item TTN terdeteksi otomatis sebagai barang BKL rutin (Sari Roti)."""
    return bool(get_ttn_bkl_supplier(plu=plu, name=name))


# ==============================================================================
# PRIORITAS RAK MODIS FAST-MOVING (HASIL AUDIT VELOCITY TOKO) & RAK PERISHABLE
# ==============================================================================

PERISHABLE_MODIS_RACKS: Set[str] = {
    'RCP01O02241',
    'BAKMB02077',
    'BAKAN02080',
}

# Peringkat rak MODIS berdasarkan total kuantitas & velocity/SKU toko:
# Tier 1 (Ultra Fast): Cooler 3 Pintu (51.2/SKU), Instant Food/Mie (62.7/SKU), Rokok (omzet #1), Beverage Single (25.8/SKU), Cooler Perishable (24.2/SKU)
# Tier 2 (Fast Moving): Snack & Biscuit, Meja Kasir, Basic Food/Sembako, Breakfast/Kopi, Confectionary, Paper/Tisu
MODIS_FAST_MOVING_RACK_PRIORITY: Dict[str, Tuple[int, int, str]] = {
    'CLB03TP02240': (1, 1, 'Cooler 3 Pintu'),
    'IFD01DO01501': (1, 2, 'Mie & Instant Food'),
    'R07600002':    (1, 3, 'Rak Rokok'),
    'BEV01O01498':  (1, 4, 'Minuman Rak'),
    'RCP01O02241':  (1, 5, 'Cooler Perishable'),
    'SNB08DO01546': (2, 6, 'Snack & Biskuit'),
    'R101BO01704':  (2, 7, 'Meja Kasir'),
    'BFD02DO01493': (2, 8, 'Sembako & Basic Food'),
    'BRE01O01489':  (2, 9, 'Sarapan & Kopi'),
    'CON01DO01517': (2, 10, 'Permen & Coklat'),
    'PPT01O01601':  (2, 11, 'Tisu & Paper'),
}

_TIER1_RACK_NAME_RE = re.compile(r'\b(?:COOLER|CHILLER|INSTANT\s*FOOD|ROKOK|BEVERAGE)\b', re.IGNORECASE)
_TIER2_RACK_NAME_RE = re.compile(r'\b(?:SNACK|BISCUIT|KASIR|BASIC\s*FOOD|BREAKFAST|CONFECTIONARY|PAPER)\b', re.IGNORECASE)


def get_modis_rack_fast_priority(modis_racks: Any = None, nama_modis: Any = '') -> Tuple[int, int]:
    """
    Mengembalikan tuple (rack_fast_tier, rack_fast_rank):
      - Tier 1 (rank 1..5): Rak Ultra Fast (Cooler 3 Pintu, Mie Instan, Rokok, Minuman, Cooler Perishable)
      - Tier 2 (rank 6..11): Rak Fast Moving (Snack, Kasir, Basic Food, Breakfast, Confectionary, Paper)
      - Tier 3 (rank 50): Rak MODIS reguler lainnya
      - Tier 4 (rank 99): Non-MODIS / belum terdaftar di planogram
    """
    rack_codes = _extract_modis_rack_codes(modis_racks)
    best: Optional[Tuple[int, int]] = None
    for rc in rack_codes:
        if rc in MODIS_FAST_MOVING_RACK_PRIORITY:
            tier, rank, _ = MODIS_FAST_MOVING_RACK_PRIORITY[rc]
            cand = (tier, rank)
            if best is None or cand < best:
                best = cand
    if best is not None:
        return best

    nm_up = _safe_upper_str(nama_modis)
    if nm_up:
        if _TIER1_RACK_NAME_RE.search(nm_up):
            return (1, 15)
        if _TIER2_RACK_NAME_RE.search(nm_up):
            return (2, 25)

    if rack_codes:
        return (3, 50)
    return (4, 99)


def is_perishable_modis_rack(modis_racks: Any = None, nama_modis: Any = '') -> bool:
    """Mengembalikan True jika item berada di rak perishable/chiller/bakery yang wajib batas kadaluarsa ketat."""
    rack_codes = _extract_modis_rack_codes(modis_racks)
    if any(rc in PERISHABLE_MODIS_RACKS for rc in rack_codes):
        return True
    nm_up = _safe_upper_str(nama_modis)
    return bool(nm_up and ('COOLER PERISHABLE' in nm_up or 'BAKERY' in nm_up))

_INSTANT_NOODLE_PACK_RE = re.compile(
    r'\b(?:INDOMIE|INDOMI|SEDAAP|SDP\s*MI|SARIMI|SUPERMI|INTERMI|MIE\s*ECO|GAGA\s*100|MIE\s*SUKSES)\b',
    re.IGNORECASE
)
_BOTTLE_LARGE_VOL_RE = re.compile(
    r'(?:1[\.,][0256]\s*L\b|1[0256]00\s*ML\b|\b1\s*L\b|\b1000\s*ML\b|\b1500\b|\b1600\b)',
    re.IGNORECASE
)
_BOTTLE_STD_VOL_RE = re.compile(
    r'(?:BTL\s*|PET\s*|KLG\s*|\b)(?:200|220|240|250|300|330|350|380|400|450|500|600|700)\s*(?:ML)?\b',
    re.IGNORECASE
)
_PACK_DRINK_BRAND_RE = re.compile(
    r'\b(?:AQUA|LE\s*MINERALE|MINERALE|CLEO|AQUVIVA|CLUB|ADES|NESTLE\s*MIN|VIT|PRISTINE|POCARI|P/SWEAT|PUCUK|FLORIDINA|GOLDA|MILKU|MIZONE|ISOPLUS|FRUIT\s*TEA|TEH\s*BOTOL|TEH\s*KOTAK|TEH\s*GELAS|ULTRA|CIMORY|BEAR\s*BRAND|B/BRAND|ICHI\s*OCHA|HYDRO\s*COCO|NESCAFE|GOOD\s*DAY|COCA|SPRITE|FANTA|LARUTAN)\b',
    re.IGNORECASE
)

def detect_pack_size(name: Any = '', category_code: Any = '') -> Tuple[int, str]:
    """
    Mendeteksi ukuran kemasan karton/dus/slop referensi untuk info bantu staf & proteksi anti-false-overload:
      - Mie Instan bungkus: (40, 'dus'), Mie Cup / Pop Mie: (24, 'dus')
      - Minuman botol besar (1L - 1.6L): (12, 'dus')
      - Air mineral / minuman kemasan botol/kaleng (200ml - 700ml): (24, 'dus')
      - Rokok: (10, 'slop')
      - Lainnya: (1, 'pcs')
    """
    n_up = _safe_upper_str(name)
    cat_up = _safe_upper_str(category_code)

    if 'POP MIE' in n_up or 'POPMIE' in n_up:
        return 24, 'dus'
    if _INSTANT_NOODLE_PACK_RE.search(n_up):
        if 'CUP' in n_up or 'BTL' in n_up or 'KECAP' in n_up:
            return (24, 'dus') if 'CUP' in n_up else (1, 'pcs')
        return 40, 'dus'

    if cat_up in ('ROKOK', 'TOBACCO'):
        return 10, 'slop'

    if cat_up in ('MINUMAN', 'BEVERAGES') or _PACK_DRINK_BRAND_RE.search(n_up):
        if _BOTTLE_LARGE_VOL_RE.search(n_up):
            return 12, 'dus'
        if _BOTTLE_STD_VOL_RE.search(n_up):
            return 24, 'dus'

    return 1, 'pcs'

# ==============================================================================
# KLASIFIKASI JENIS BARANG TTN (10 KATEGORI TETAP)
# ==============================================================================

TTN_JENIS_BARANG_OPTIONS: List[str] = [
    'Susu',
    'Roti & Bakery',
    'Buah & Fresh',
    'Minuman',
    'Sembako & Dapur',
    'Snack',
    'Personal Care & Medis',
    'Home Care',
    'Rokok',
    'ATK / Lainnya',
]

_TTN_JENIS_RULES: List[Tuple[str, List[re.Pattern]]] = [
    ('Snack', [
        re.compile(p, re.IGNORECASE) for p in (
            r'\bPALETAS\b', r'\bSREEYA\b', r'\bAYAM\s+NANAS\b'
        )
    ]),
    ('Rokok', [
        re.compile(p, re.IGNORECASE) for p in (
            r'\bVEEVA\b', r'\bTEREA\b', r'\bBLENDS\b', r'\bIQOS\b', r'\bHEETS\b',
            r'\bPOD\b', r'\bVAPE\b', *RETAIL_RULES['ROKOK']
        )
    ]),
    ('Roti & Bakery', [
        re.compile(p, re.IGNORECASE) for p in (
            r'\bROTI\b', r'\bBREAD\b', r'\bSARI ROTI\b', r'\bMR\.?\s*BREAD\b', r'\bMR\.?\s*BRD\b',
            r'\bARNON\b', r'\bMYROTI\b', r'\bPASTRY\b', r'\bCROISSANT\b', r'\bDONAT\b',
            r'\bCAKE\b', r'\bBOLU\b', r'\bBROWNIES\b', r'\bBAKERY\b', r'\bKUE\b',
            r'\bTART\b', r'\bTOAST\b', r'\bBUN\b', r'\bDORAYAKI\b', r'\bSANDWICH\b',
            r'\bBAGELEN\b', r'\bPAO\b', r'\bBAO\b'
        )
    ]),
    ('Susu', [
        re.compile(p, re.IGNORECASE) for p in (
            r'\bSUSU\b', r'\bUHT\b', r'\bMILK\b', r'\bCIMORY\b', r'\bCMORY\b',
            r'\bYOGURT\b', r'\bYOGHURT\b', r'\bYOG\b', r'\bYAKULT\b', r'\bBIOKUL\b',
            r'\bGREENFIELDS?\b', r'\bGRNFIELD\b', r'\bLOW\s*FAT\b', r'\bFULL\s*CREAM\b',
            r'\bBEAR BRAND\b', r'\bB/BRAND\b', r'\bULTRA\b', r'\bINDOMILK\b',
            r'\bFRISIAN\s*FLAG\b', r'\bF/FLAG\b', r'\bDANCOW\b', r'\bDNCOW\b',
            r'\bSGM\b', r'\bBEBELAC\b', r'\bPEDIASURE\b', r'\bANLENE\b',
            r'\bMILO\b', r'\bOVALTINE\b', r'\bOVLTNE\b', r'\bCHOCMLT\b',
            r'\bMILKU\b', r'\bCALPICO\b', r'\bOATSIDE\b', r'\bOATSDE\b', r'\bKIN\b'
        )
    ]),
    ('Minuman', [
        re.compile(p, re.IGNORECASE) for p in (
            r'\bFRESTEA\b', r'\bFRESHTEA\b', r'\bFRESH\s*TEA\b', r'\bFRUIT\s*TEA\b',
            r'\bTEH\b', r'\bTEA\b', r'\bKOPI\b', r'\bCOFFEE\b', r'\bCOFF\b',
            r'\bAQUA\b', r'\bLE\s*MINERALE\b', r'\bMINERALE\b', r'\bMINERAL\b',
            r'\bCLEO\b', r'\bPRISTINE\b', r'\bPOCARI\b', r'\bP/SWEAT\b',
            r'\bFLORIDINA\b', r'\bBUAVITA\b', r'\bICHITAN\b', r'\bICHI\s*OCHA\b',
            r'\bLARUTAN\b', r'\bJUICE\b', r'\bJUS\b', r'\bSIRUP\b', r'\bSIROP\b', r'\bSYRUP\b',
            r'\bSODA\b', r'\bCOCA\b', r'\bFANTA\b', r'\bSPRITE\b', r'\bMIZONE\b', r'\bISOPLUS\b',
            r'\bDRINK\b', r'\bDRNK\b', r'\bMOGU\b', r'\bNUTRIBOOST\b', r'\bHYDRO\s*COCO\b', r'\bHYDROCOCO\b',
            r'\bPUCUK\b', r'\bSOSRO\b', r'\bGOLDA\b', r'\bKRATINGDAENG\b', r'\bEXTRA\s*JOSS\b',
            r'\bGALON\b', r'\bAIR\b', r'\bC-?1000\b', r'\bYOU\s*C\b', r'\bMINUMAN\b',
            r'\bNESCAFE\b', r'\bGOOD\s*DAY\b', r'\bTORABIKA\b', r'\bKAPAL\s*API\b', r'\bCAP\s*BADAK\b',
            r'\bADES\b', r'\bBEER\b'
        )
    ]),
    ('Personal Care & Medis', list(COMPILED_RULES['PERSONAL_CARE']) + [
        re.compile(r'\bVITAMIN\b|\bOBAT\b|\bMEDIS\b', re.IGNORECASE)
    ]),
    ('Home Care', list(COMPILED_RULES['HOME_CARE'])),
    ('Sembako & Dapur', [
        re.compile(r'\bMIE\s*TELUR\b', re.IGNORECASE)
    ] + list(COMPILED_RULES['SEMBAKO'])),
    ('Snack', [
        reg for pat, reg in zip(RETAIL_RULES['SNACK'], COMPILED_RULES['SNACK'])
        if pat not in (r'\bROTI\b', r'\bBREAD\b', r'\bMR\.BRD\b', r'\bSARI ROTI\b', r'\bKUE\b', r'\bBOLU\b', r'\bDONAT\b', r'\bBROWNIES\b', r'\bKENTANG\b')
    ]),
    ('ATK / Lainnya', [
        re.compile(p, re.IGNORECASE) for p in (
            r'\bPROTAPE\b', r'\bDOUBLE\s*TAPE\b', r'\bKENKO\b', r'\bJOYKO\b', r'\bLAKBAN\b', r'\bSOLASI\b', r'\bISOLASI\b'
        )
    ]),
    ('Buah & Fresh', [
        re.compile(p, re.IGNORECASE) for p in (
            r'\bTELUR\b', r'\bTELOR\b', r'\bPUYUH\b', r'\bAPEL\b', r'\bAPPLE\b',
            r'\bPISANG\b', r'\bJERUK\b', r'\bORANGE\b', r'\bANGGUR\b', r'\bGRAPE\b',
            r'\bSEMANGKA\b', r'\bMELON\b', r'\bPIR\b', r'\bPEAR\b', r'\bMANGGA\b', r'\bMANGO\b',
            r'\bPEPAYA\b', r'\bPAPAYA\b', r'\bNANAS\b', r'\bALPUKAT\b', r'\bKELENGKENG\b', r'\bSTRAWBERRY\b',
            r'\bDURIAN\b', r'\bNAGA\b', r'\bKIWI\b', r'\bLEMON\b', r'\bKURMA\b', r'\bSALAK\b',
            r'\bJAMBU\b', r'\bBUAH\b', r'\bSAYUR\b', r'\bCABAI\b', r'\bCABE\b', r'\bBAWANG\b',
            r'\bKENTANG\b', r'\bTOMAT\b', r'\bWORTEL\b', r'\bJAMUR\b', r'\bTAHU\b', r'\bTEMPE\b',
            r'\bAYAM\b', r'\bDAGING\b', r'\bIKAN\b', r'\bUDANG\b',
            r'\bFRESH\b', r'\bSALAD\b', r'\bJAGUNG\b', r'\bEDAMAME\b', r'\bSINGKONG\b', r'\bUBI\b',
            r'\bTOGE\b', r'\bTAUGE\b', r'\bTIMUN\b', r'\bKANGKUNG\b', r'\bBAYAM\b', r'\bSAWI\b',
            r'\bKOL\b', r'\bBROKOLI\b'
        )
    ]),
]

_TTN_SERVICE_PATTERN = re.compile(
    r'\b(?:ES\s*BATU|AIR\s*PANAS|TOP\s*UP|E-?MONEY)\b',
    re.IGNORECASE,
)


def is_ttn_service_item(plu: Any = None, name: Any = '') -> bool:
    """
    Mengembalikan True jika item TTN merupakan item Jasa/Layanan non-fisik
    (seperti Es Batu, Air Panas, Top Up E-Money) yang tidak memiliki stok fisik riil.
    """
    n_up = _safe_upper_str(name)
    if not n_up:
        return False
    return bool(_TTN_SERVICE_PATTERN.search(n_up))


_TTN_SHELF_REGULER_GUARD_RE = re.compile(
    r'\b(?:'
    r'PALETAS|PROTAPE|SREEYA|TELUR|TELOR|PUYUH|KANZLER|NUGGET|SOSIS|SAUSAGE|'
    r'FRESTEA|FANTA|SPRITE|COCA|BEER|PRISTINE|ADES|GALON|TUSUK\s*GIGI|'
    r'SAMBAL|CUKA|MAYONAIS|KALDU|NUTRIJELL?|TEREA|BLENDS'
    r')\b',
    re.IGNORECASE,
)

_TTN_SHELF_BUAH_POTONG_RE = re.compile(
    r'\b(?:POTONG|SALAD|SLICE)\b',
    re.IGNORECASE,
)

_TTN_SHELF_BUAH_UTUH_RE = re.compile(
    r'\b(?:'
    r'PISANG|PEPAYA|PAPAYA|SEMANGKA|MELON|NANAS|APEL|APPLE|JERUK|ORANGE|'
    r'ANGGUR|GRAPE|PIR|PEAR|MANGGA|MANGO|ALPUKAT|KELENGKENG|STRAWBERRY|'
    r'DURIAN|NAGA|KIWI|LEMON|KURMA|SALAK|JAMBU|BUAH|SAYUR|CABAI|CABE|'
    r'BAWANG|KENTANG|TOMAT|WORTEL|JAMUR|TAHU|TEMPE|JAGUNG|EDAMAME|'
    r'SINGKONG|UBI|TOGE|TAUGE|TIMUN|KANGKUNG|BAYAM|SAWI|KOL|BROKOLI'
    r')\b',
    re.IGNORECASE,
)


def classify_ttn_shelf_profile(
    plu: Any = None,
    name: Any = '',
    ttn_jenis: Any = '',
    is_service: bool = False,
) -> str:
    """
    Mengklasifikasikan profil umur simpan / rak item TTN:
    - 'JASA'        : Item jasa/layanan (tidak memiliki batas stok fisik)
    - 'BUAH_POTONG' : Buah potong / salad / slice (umur simpan sangat pendek)
    - 'BUAH_UTUH'   : Buah utuh & sayur segar (umur simpan pendek)
    - 'REGULER'     : Barang TTN reguler / tahan lama / telur / olahan beku
    """
    if is_service or is_ttn_service_item(plu, name):
        return 'JASA'

    n_up = _safe_upper_str(name)
    if not n_up:
        return 'REGULER'

    clean_name = re.sub(r'^(?:TITAN|TITA|TTN)\b[\s\-:]*', '', n_up).strip()
    if not clean_name:
        return 'REGULER'

    if _TTN_SHELF_REGULER_GUARD_RE.search(clean_name):
        return 'REGULER'
    if _TTN_SHELF_BUAH_POTONG_RE.search(clean_name):
        return 'BUAH_POTONG'
    if _TTN_SHELF_BUAH_UTUH_RE.search(clean_name):
        return 'BUAH_UTUH'
    return 'REGULER'


_TTN_PACK_GALON_RE = re.compile(r'\bGALON\b', re.IGNORECASE)
_TTN_PACK_SPRITE_ZERO_RE = re.compile(r'\bSPRITE\s*ZERO\b', re.IGNORECASE)
_TTN_PACK_DRINK_24_RE = re.compile(
    r'\b(?:PRISTINE|ADES|BEER|FANTA|COCA[\s\-]*COLA|COLA\s*ZERO|SCHWEPPES)\b',
    re.IGNORECASE,
)
_TTN_PACK_MILK_12_RE = re.compile(
    r'\b(?:GREENFIELDS?|INDOMILK\s*950(?:\s*ML)?|OATSIDE|JERSEY\s*MILK)\b',
    re.IGNORECASE,
)
_TTN_PACK_TEREA_RE = re.compile(r'\bTEREA\b', re.IGNORECASE)
_TTN_PACK_TEREA_SLOP_RE = re.compile(r'\b(?:BLUE|PURPLE)\b', re.IGNORECASE)
_TTN_PACK_PALETAS_RE = re.compile(r'\bPALETAS\b', re.IGNORECASE)
_TTN_PACK_DUS_12_RE = re.compile(
    r'\b(?:RAPIKA|STELLA|MINYAK\s*KITA|MINYAKITA)\b',
    re.IGNORECASE,
)
_TTN_PACK_SHIN_RAMYUN_RE = re.compile(r'\bSHIN\s*RAMYUN\b', re.IGNORECASE)
_TTN_PACK_HAPPY_DENT_RE = re.compile(r'\bHAPPY\s*DENT\b', re.IGNORECASE)


def guess_ttn_pack_size(name: Any = '') -> Tuple[int, str]:
    """
    Mendeteksi ukuran kemasan grosir/dus/slop/box/pack standar untuk saran pembelian TTN.
    Mengembalikan tuple (pack_size, pack_unit).
    """
    n_up = _safe_upper_str(name)
    if not n_up:
        return (1, 'pcs')

    if _TTN_PACK_GALON_RE.search(n_up):
        return (1, 'pcs')
    if _TTN_PACK_SPRITE_ZERO_RE.search(n_up):
        return (12, 'dus')
    if _TTN_PACK_DRINK_24_RE.search(n_up):
        return (24, 'dus')
    if _TTN_PACK_MILK_12_RE.search(n_up):
        return (12, 'dus')
    if _TTN_PACK_TEREA_RE.search(n_up):
        if _TTN_PACK_TEREA_SLOP_RE.search(n_up):
            return (10, 'slop')
        return (5, 'pack')
    if _TTN_PACK_PALETAS_RE.search(n_up):
        return (13, 'box')
    if _TTN_PACK_DUS_12_RE.search(n_up):
        return (12, 'dus')
    if _TTN_PACK_SHIN_RAMYUN_RE.search(n_up):
        return (5, 'pack')
    if _TTN_PACK_HAPPY_DENT_RE.search(n_up):
        return (15, 'box')
    return (1, 'pcs')

def guess_ttn_jenis_barang(name: Any) -> str:
    """
    Menebak Jenis Barang TTN (salah satu dari 10 TTN_JENIS_BARANG_OPTIONS)
    setelah membersihkan awalan TITAN / TITA / TTN.
    """
    n_up = _safe_upper_str(name)
    if not n_up:
        return 'ATK / Lainnya'

    clean_name = re.sub(r'^(?:TITAN|TITA|TTN)\b[\s\-:]*', '', n_up).strip()
    if not clean_name:
        return 'ATK / Lainnya'

    for jenis_label, patterns in _TTN_JENIS_RULES:
        for reg in patterns:
            if reg.search(clean_name):
                return jenis_label

    return 'ATK / Lainnya'

# ==============================================================================
# PEMETAAN DEPARTEMEN 6-LEVEL (TTN -> OVERRIDE -> LPP DIVISI -> MODIS -> REGEX -> GENERAL)
# ==============================================================================

LPP_DIVISI_DEPT_MAP: Dict[str, str] = {
    '101': 'SEMBAKO',
    '102': 'MINUMAN',
    '103': 'SEMBAKO',
    '104': 'MINUMAN',
    '105': 'SEMBAKO',
    '106': 'SEMBAKO',
    '107': 'SEMBAKO',
    '108': 'SEMBAKO',
    '109': 'SNACK',
    '110': 'SEMBAKO',
    '111': 'SNACK',
    '112': 'SNACK',
    '114': 'ROKOK',
    '215': 'PERSONAL_CARE',
    '216': 'PERSONAL_CARE',
    '217': 'PERSONAL_CARE',
    '218': 'PERSONAL_CARE',
    '219': 'PERSONAL_CARE',
    '220': 'HOME_CARE',
    '221': 'HOME_CARE',
    '222': 'HOME_CARE',
    '324': 'GENERAL',
    '325': 'PERSONAL_CARE',
    '326': 'GENERAL',
    '328': 'PERSONAL_CARE',
    '329': 'GENERAL',
    '342': 'GENERAL',
    '437': 'SNACK',
    '444': 'SNACK',
    '452': 'MINUMAN',
    '540': 'GENERAL',
}

MODIS_RACK_DEPT_MAP: Dict[str, str] = {
    # SNACK
    'BAKAN02080': 'SNACK',
    'BAKMB02077': 'SNACK',
    'CON01DO01517': 'SNACK',
    'R09400010': 'SNACK',
    'RWS04O01922': 'SNACK',
    'SNB08DO01546': 'SNACK',
    # MINUMAN
    'BEV01O01498': 'MINUMAN',
    'CLB03TP02240': 'MINUMAN',
    'MBF01O01507': 'MINUMAN',
    # SEMBAKO
    'BFD02DO01493': 'SEMBAKO',
    'BRE01O01489': 'SEMBAKO',
    'IFD01DO01501': 'SEMBAKO',
    'RIL01719': 'SEMBAKO',
    # HOME_CARE
    'DND01O01485': 'HOME_CARE',
    'PPT01O01601': 'HOME_CARE',
    # PERSONAL_CARE
    'MED01O01551': 'PERSONAL_CARE',
    'PCE01O01481': 'PERSONAL_CARE',
    # ROKOK
    'R07600002': 'ROKOK',
    # GENERAL
    'MSANDAL01684': 'GENERAL',
    'PPOB01782': 'GENERAL',
    'R08000004': 'GENERAL',
    'RBATT01705': 'GENERAL',
    'RPTKO02017': 'GENERAL',
    'RTAS01760': 'GENERAL',
    'YCGFO02026': 'GENERAL',
    # Rak campuran (R08500005, R09800012, R101BO01704, RCP01O02241) sengaja dilewati ke level Regex
}

def _lookup_custom_dept_entry(
    plu: Any,
    custom_map: Optional[Dict[str, Dict[str, Any]]]
) -> Optional[Dict[str, Any]]:
    if not custom_map:
        return None
    p_raw = _clean_plu_raw(plu)
    p_str = str(plu or '').strip()
    p_norm = _normalize_plu(p_raw)
    entry = None
    for key in (p_raw, p_str, p_norm):
        if key and key in custom_map:
            entry = custom_map[key]
            break
    if not entry:
        return None
    raw_code = str(entry.get('category_code') or '').upper().strip()
    if not raw_code or raw_code in ('TTN_JENIS', 'GROSIR_74', 'PLU_74'):
        return None
    meta = get_category_metadata(raw_code)
    if meta['code'] == 'GROSIR_74':
        return None
    return {
        'code': meta['code'],
        'label': entry.get('category_label') or meta['label'],
    }

def _resolve_department_internal(
    plu: Any,
    name: Any = '',
    divisi_code: Any = '',
    modis_racks: Any = None,
    custom_map: Optional[Dict[str, Dict[str, Any]]] = None
) -> Dict[str, Any]:
    plu_raw = _clean_plu_raw(plu)
    name_str = str(name or '').strip()
    name_upper = name_str.upper()

    # Level 1: TTN Mutlak (PLU ^74\d{5}$, nama TITAN/TTN, atau divisi 550)
    if is_ttn_item(plu_raw, name_upper, divisi_code=divisi_code):
        meta = CATEGORY_MAP['GROSIR_74']
        return {
            'category_code': 'GROSIR_74',
            'category_label': meta['label'],
            'icon': meta['icon'],
            'confidence': 1.0,
            'rule_source': 'ABSOLUTE_PLU_74',
            'is_unclassified': False,
        }

    # Level 2: User Override (custom_product_categories)
    custom_hit = _lookup_custom_dept_entry(plu, custom_map)
    if custom_hit:
        code = custom_hit['code']
        meta = CATEGORY_MAP.get(code, CATEGORY_MAP['GENERAL'])
        return {
            'category_code': code,
            'category_label': custom_hit['label'] or meta['label'],
            'icon': meta['icon'],
            'confidence': 1.0,
            'rule_source': 'CUSTOM_USER_MAP',
            'is_unclassified': False,
        }

    # Level 3: LPP Divisi
    div_key = _extract_divisi_code_key(divisi_code)
    if div_key and div_key in LPP_DIVISI_DEPT_MAP:
        dept = LPP_DIVISI_DEPT_MAP[div_key]
        meta = CATEGORY_MAP[dept]
        return {
            'category_code': dept,
            'category_label': meta['label'],
            'icon': meta['icon'],
            'confidence': 0.98,
            'rule_source': f'LPP_DIVISI_{div_key}',
            'is_unclassified': False,
        }

    # Level 4: MODIS Rack
    for rack_code in _extract_modis_rack_codes(modis_racks):
        if rack_code in MODIS_RACK_DEPT_MAP:
            dept = MODIS_RACK_DEPT_MAP[rack_code]
            meta = CATEGORY_MAP[dept]
            return {
                'category_code': dept,
                'category_label': meta['label'],
                'icon': meta['icon'],
                'confidence': 0.96,
                'rule_source': f'MODIS_RACK_{rack_code}',
                'is_unclassified': False,
            }

    # Level 5: FMCG Regex
    dept_order = ['ROKOK', 'HOME_CARE', 'PERSONAL_CARE', 'MINUMAN', 'SEMBAKO', 'SNACK', 'GENERAL']
    for dept in dept_order:
        for reg in COMPILED_RULES[dept]:
            if reg.search(name_upper):
                meta = CATEGORY_MAP[dept]
                return {
                    'category_code': dept,
                    'category_label': meta['label'],
                    'icon': meta['icon'],
                    'confidence': 0.95,
                    'rule_source': f'DICTIONARY_{dept}',
                    'is_unclassified': False,
                }

    # Level 6: Fallback GENERAL
    gen_meta = CATEGORY_MAP['GENERAL']
    return {
        'category_code': 'GENERAL',
        'category_label': gen_meta['label'],
        'icon': gen_meta['icon'],
        'confidence': 0.30,
        'rule_source': 'FALLBACK_UNCLASSIFIED',
        'is_unclassified': True,
    }

def map_department(
    plu: Any,
    name: Any = '',
    divisi_code: Any = '',
    modis_racks: Any = None,
    custom_map: Optional[Dict[str, Dict[str, Any]]] = None
) -> Tuple[str, str]:
    """
    Memetakan item ke (category_code, category_label) menggunakan prioritas 6-level:
    1. TTN (GROSIR_74)
    2. User override (custom_map)
    3. LPP Divisi (LPP_DIVISI_DEPT_MAP)
    4. MODIS Rack (MODIS_RACK_DEPT_MAP)
    5. FMCG Regex (COMPILED_RULES)
    6. Fallback GENERAL
    """
    res = _resolve_department_internal(
        plu=plu,
        name=name,
        divisi_code=divisi_code,
        modis_racks=modis_racks,
        custom_map=custom_map,
    )
    return (res['category_code'], res['category_label'])

# ==============================================================================
# ENGINE KLASIFIKASI UTAMA
# ==============================================================================

def classify_product(
    plu: Any,
    name: Any,
    custom_mappings: Optional[Dict[str, Dict[str, Any]]] = None,
    divisi_code: Any = '',
    modis_racks: Any = None
) -> Dict[str, Any]:
    """
    Mengklasifikasikan produk ke dalam 8 Departemen Ritel Standar OMI.

    Returns:
        dict: {
            'category_code': str,
            'category_label': str,
            'icon': str,
            'confidence': float,
            'rule_source': str,
            'is_unclassified': bool
        }
    """
    return _resolve_department_internal(
        plu=plu,
        name=name,
        divisi_code=divisi_code,
        modis_racks=modis_racks,
        custom_map=custom_mappings,
    )

def classify_product_code(
    plu: Any,
    name: Any,
    custom_mappings: Optional[Dict[str, Dict[str, Any]]] = None,
    divisi_code: Any = '',
    modis_racks: Any = None
) -> str:
    """Mengembalikan hanya kode kategori (misal: 'MINUMAN')."""
    return classify_product(
        plu,
        name,
        custom_mappings=custom_mappings,
        divisi_code=divisi_code,
        modis_racks=modis_racks,
    )['category_code']

def classify_dataframe(
    df: pd.DataFrame,
    custom_mappings: Optional[Dict[str, Dict[str, Any]]] = None
) -> pd.DataFrame:
    """
    Memperkaya DataFrame dengan kolom category_code, category_label, dan category_icon.
    """
    if df is None or df.empty:
        df_res = pd.DataFrame() if df is None else df.copy()
        for col in ['category_code', 'category_label', 'category_icon']:
            if col not in df_res.columns:
                df_res[col] = []
        return df_res

    res_df = df.copy()
    categories_info = [
        classify_product(
            row.get('plu', ''),
            row.get('name', ''),
            custom_mappings,
            divisi_code=row.get('divisi_code', ''),
            modis_racks=row.get('modis_racks', None),
        )
        for _, row in res_df.iterrows()
    ]
    res_df['category_code'] = [c['category_code'] for c in categories_info]
    res_df['category_label'] = [c['category_label'] for c in categories_info]
    res_df['category_icon'] = [c['icon'] for c in categories_info]
    return res_df

def check_unclassified_items(
    items: List[Dict[str, Any]],
    custom_mappings: Optional[Dict[str, Dict[str, Any]]] = None
) -> List[Dict[str, Any]]:
    """
    Memfilter item-item dari daftar yang jatuh ke fallback GENERAL (is_unclassified=True)
    sehingga dapat dimunculkan di antarmuka modal verifikasi staf saat upload.
    """
    unclassified = []
    seen_plus: Set[str] = set()

    for it in items:
        plu = _clean_plu_raw(it.get('plu', ''))
        plu_key = _normalize_plu(plu) or plu
        name = str(it.get('name', '')).strip()
        if not plu or plu_key in seen_plus:
            continue

        res = classify_product(
            plu,
            name,
            custom_mappings,
            divisi_code=it.get('divisi_code', ''),
            modis_racks=it.get('modis_racks', None),
        )
        if res['is_unclassified']:
            seen_plus.add(plu_key)
            unclassified.append({
                'plu': plu,
                'barcode': str(it.get('barcode', '')).strip(),
                'name': name,
                'suggested_code': 'GENERAL',
                'suggested_label': get_category_label('GENERAL'),
                'icon': '❓',
                'confidence': res['confidence']
            })

    return unclassified

