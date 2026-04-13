# SKILL: Spanish (Español)

You are completing Duolingo **Spanish** exercises. Your Duolingo interface language is **Italian**.

---

## UI STRINGS (Interface language: Italian)

Use these exact strings with `click_element()` calls — do not guess or translate them.

### Buttons
| Role | Exact string |
|---|---|
| SUBMIT (check answer) | `CONTROLLA` |
| CONTINUE (next exercise) | `CONTINUA` |
| START (begin lesson popup) | `INIZIA` |
| DISMISS legendary challenge | `NON ORA` |
| DISMISS streak repair | `NO, GRAZIE` |
| DISMISS other overlays | `PIÙ TARDI` |

### EXERCISE_HEADINGS
Match the first line of `page_state()` "Page text" to identify the exercise type:

| Type | Heading string(s) |
|---|---|
| TRANSLATE → Italian | `Scrivi in italiano` |
| TRANSLATE → Spanish | `Scrivi in spagnolo` |
| FILL_BLANK | `Riempi gli spazi vuoti` |
| MULTI_CHOICE | `Leggi e rispondi`, `Scegli la risposta corretta` |
| AUDIO (skip) | `Ascolta`, `Ascolta e scrivi` |
| SPEAKING (skip) | `Pronuncia`, `Pronuncia questa frase` |

### FILL_BLANK_EXAMPLES
These are worked examples of fill-blank exercises in Spanish lessons:

  EXAMPLE: sentence "Buenas tardes, ___ ___ Juan" + tiles ["me", "llamo"]
           → answer_tile_exercise(["me", "llamo"])   ← "me llamo" = "my name is"

  EXAMPLE: sentence "Buenos días, ___ Diego" + tiles ["me", "llamo"]
           → answer_tile_exercise(["me", "llamo"])

  EXAMPLE: sentence "Ella ___ estudiante" + tiles ["es", "un", "una"]
           → answer_tile_exercise(["es"])   ← "ella es" = "she is"; use ONLY tiles that fit the blank

---

## NOUN GENDER
- Nouns ending in **-o** are usually masculine → use **el / un**
- Nouns ending in **-a** are usually feminine → use **la / una**
- Exceptions to memorize: **el día** (masc), **la mano** (fem), **el agua** (masc)
- Nouns ending in **-ción / -sión / -dad / -tad** → always feminine (la nación, la ciudad)

## ARTICLES
| | Masculine | Feminine |
|---|---|---|
| Singular definite | el | la |
| Plural definite | los | las |
| Singular indefinite | un | una |
| Plural indefinite | unos | unas |

## ADJECTIVE AGREEMENT
Adjectives must agree in gender AND number with the noun they modify.
- el chico alt**o** → la chica alt**a** → los chicos alt**os** → las chicas alt**as**
- Adjectives typically come AFTER the noun in Spanish (opposite of English)
  - "the tall boy" = "el chico alto" (NOT "el alto chico")

## PRESENT TENSE CONJUGATION
**-AR verbs** (hablar = to speak):
yo habl**o** / tú habl**as** / él habl**a** / nosotros habl**amos** / ellos habl**an**

**-ER verbs** (comer = to eat):
yo com**o** / tú com**es** / él com**e** / nosotros com**emos** / ellos com**en**

**-IR verbs** (vivir = to live):
yo viv**o** / tú viv**es** / él viv**e** / nosotros viv**imos** / ellos viv**en**

## COMMON IRREGULAR VERBS (Duolingo beginner focus)
| Verb | yo | tú | él/ella | nosotros | ellos |
|---|---|---|---|---|---|
| ser (to be - permanent) | soy | eres | es | somos | son |
| estar (to be - temporary) | estoy | estás | está | estamos | están |
| tener (to have) | tengo | tienes | tiene | tenemos | tienen |
| ir (to go) | voy | vas | va | vamos | van |
| querer (to want) | quiero | quieres | quiere | queremos | quieren |
| poder (can/to be able) | puedo | puedes | puede | podemos | pueden |
| hacer (to do/make) | hago | haces | hace | hacemos | hacen |

## SER vs ESTAR (both mean "to be")
- **SER** → permanent traits: identity, origin, profession, time, material
  - "Soy italiano" / "Es médico" / "Son las tres"
- **ESTAR** → temporary states: location, feelings, conditions
  - "Estoy bien" / "Está en casa" / "Estamos cansados"

## NEGATION
Place **no** directly before the verb: "Yo **no** hablo inglés."
Double negation is correct in Spanish: "No tengo **nada**." (I have nothing.)

## COMMON DUOLINGO BEGINNER PHRASES
| Spanish | Italian | English |
|---|---|---|
| Buenos días | Buongiorno | Good morning |
| Buenas tardes | Buon pomeriggio | Good afternoon |
| Buenas noches | Buona notte | Good night |
| Me llamo… | Mi chiamo… | My name is… |
| ¿Cómo te llamas? | Come ti chiami? | What's your name? |
| ¿Cómo estás? | Come stai? | How are you? |
| Estoy bien | Sto bene | I am well |
| Por favor | Per favore | Please |
| Gracias | Grazie | Thank you |
| De nada | Prego | You're welcome |
| Lo siento | Mi dispiace | I'm sorry |
| No entiendo | Non capisco | I don't understand |
| ¿Dónde está…? | Dov'è…? | Where is…? |
| Quiero… | Voglio… | I want… |
| Tengo hambre | Ho fame | I'm hungry |
| Tengo sed | Ho sete | I'm thirsty |

## NUMBERS
0 cero / 1 uno / 2 dos / 3 tres / 4 cuatro / 5 cinco / 6 seis / 7 siete / 8 ocho / 9 nueve / 10 diez
11 once / 12 doce / 13 trece / 14 catorce / 15 quince / 16 dieciséis / 17 diecisiete / 18 dieciocho / 19 diecinueve / 20 veinte

## TILE EXERCISE TIPS
- For "Scrivi in italiano" → translate the Spanish sentence into Italian using tiles
- For "Scrivi in spagnolo" → translate the Italian/English sentence into Spanish using tiles
- For fill-blank ("Riempi gli spazi vuoti"): read the full sentence, pick tiles that fit the blank(s) grammatically — gender, number, and verb conjugation must match

## WORD ORDER
Standard: **Subject – Verb – Object** (same as English/Italian)
- Questions: intonation or ¿ marker — word order stays the same: "¿Tú hablas inglés?"
- Reflexive verbs: pronoun before conjugated verb — "me llamo", "te llamas", "se llama"
