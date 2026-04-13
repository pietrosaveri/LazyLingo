# SKILL: English UI (Interface in English)

This skill is for when the Duolingo interface language is set to **English** instead of Italian.
Load this skill with `--skill english_ui` to replace Italian button/prompt strings with their English equivalents.

---

## BUTTON & UI STRING MAPPINGS

| Italian (default) | English equivalent |
|---|---|
| CONTROLLA | CHECK |
| CONTINUA | CONTINUE |
| NON ORA | NOT NOW |
| NO, GRAZIE | NO THANKS |
| PIÙ TARDI | MAYBE LATER |
| INIZIA | START |
| SALTA | SKIP |
| SALTARE | SKIP |

## EXERCISE HEADINGS

| Italian (default) | English equivalent |
|---|---|
| Scrivi in italiano | Write in Italian |
| Scrivi in inglese | Write in English |
| Scrivi in spagnolo | Write in Spanish |
| Scrivi in francese | Write in French |
| Scrivi in portoghese | Write in Portuguese |
| Scrivi in tedesco | Write in German |
| Riempi gli spazi vuoti | Fill in the blanks |
| Scegli la risposta corretta | Choose the correct answer |
| Leggi e rispondi | Read and respond |
| Pronuncia questa frase | Speak this sentence |
| Ascolta e seleziona | Listen and select |

## INTERSTITIAL & OVERLAY DISMISSAL
When the interface is in English, these overlays appear instead of Italian ones:
- Legendary challenge → dismiss button says **"NOT NOW"**
- Streak repair / offers → **"NO THANKS"** or **"MAYBE LATER"**
- Chest / reward screens → **"CONTINUE"**

## WORKFLOW CHANGES WITH ENGLISH UI
- `click_element("CONTROLLA")` → use `click_element("CHECK")`
- `click_element("CONTINUA")` → use `click_element("CONTINUE")`
- `click_element("NON ORA")` → use `click_element("NOT NOW")`
- All exercise type detection from `page_state()` will return English headings — match those instead

## NOTE
`mcp_server.py` hardcodes Italian dismiss strings in `_INTERSTITIAL_DISMISS_TEXTS`.
When using this skill, those entries won't match. The agent should prefer `click_element(text)` with the English equivalents listed above when UI is in English.
