# SKILL: Italian (Italiano)

You are completing Duolingo **Italian** exercises. Your Duolingo interface language is **English**.

---

## UI STRINGS (Interface language: English)

Use these exact strings with `click_element()` calls — do not guess or translate them.

### Buttons
| Role | Exact string |
|---|---|
| SUBMIT (check answer) | `CHECK` |
| CONTINUE (next exercise) | `CONTINUE` |
| START (begin lesson popup) | `START` |
| DISMISS legendary challenge | `NOT NOW` |
| DISMISS streak repair | `NO THANKS` |
| DISMISS other overlays | `MAYBE LATER` |

### EXERCISE_HEADINGS
Match the first line of `page_state()` "Page text" to identify the exercise type:

| Type | Heading string(s) |
|---|---|
| TRANSLATE → English | `Write in English` |
| TRANSLATE → Italian | `Write in Italian` |
| FILL_BLANK | `Fill in the blank`, `Fill in the blanks` |
| MULTI_CHOICE | `Choose the correct translation`, `Tap the correct translation` |
| AUDIO (skip) | `Tap what you hear`, `Type what you hear` |
| SPEAKING (skip) | `Speak this sentence`, `Read this aloud` |

### FILL_BLANK_EXAMPLES
These are worked examples of fill-blank exercises in Italian lessons:

  EXAMPLE: sentence "Io ___ uno studente" + tiles ["sono", "sei", "è"]
           → answer_tile_exercise(["sono"])   ← "io sono" = "I am"

  EXAMPLE: sentence "___ hai fame?" + tiles ["Tu", "Lei", "Lui"]
           → answer_tile_exercise(["Tu"])   ← informal "you"; "Tu hai fame" = "You are hungry"

  EXAMPLE: sentence "La ragazza ___ un libro" + tiles ["legge", "leggi", "leggono"]
           → answer_tile_exercise(["legge"])   ← lei → 3rd person singular

---

## NOUN GENDER
- Nouns ending in **-o** are usually masculine → use **il / un**
- Nouns ending in **-a** are usually feminine → use **la / una**
- Nouns ending in **-e** can be either → learn per word (il padre, la madre)
- Plural: **-o / -e → -i** (masculine); **-a → -e** (feminine); **-e → -i** (both)

## ARTICLES
| | Masculine | Feminine |
|---|---|---|
| Singular definite | il / lo / l' | la / l' |
| Plural definite | i / gli | le |
| Singular indefinite | un / uno | una / un' |

**When to use `lo` / `gli` (masculine):** before s+consonant, z, gn, ps, x, y
- lo studente, lo zaino → gli studenti, gli zaini

**Elision:** il → l', la → l', una → un' before a vowel
- l'uomo, l'amica, un'amica

## ADJECTIVE AGREEMENT
Adjectives agree in gender and number with the noun.
- il gatto ner**o** → la gatta ner**a** → i gatti ner**i** → le gatte ner**e**
- Adjectives ending in **-e** (masc/fem same): un uomo felice → una donna felice
- Most adjectives come AFTER the noun: "un libro interessante"
- Common exceptions before noun: **bello, brutto, buono, cattivo, grande, piccolo**

## PRESENT TENSE CONJUGATION
**-ARE verbs** (parlare = to speak):
io parlo / tu parli / lui parla / noi parliamo / voi parlate / loro parlano

**-ERE verbs** (leggere = to read):
io leggo / tu leggi / lui legge / noi leggiamo / voi leggete / loro leggono

**-IRE verbs** (dormire = to sleep):
io dormo / tu dormi / lui dorme / noi dormiamo / voi dormite / loro dormono

**-IRE (isc) verbs** (capire = to understand):
io capisc**o** / tu capisc**i** / lui capisc**e** / noi capiamo / voi capite / loro capisc**ono**

## COMMON IRREGULAR VERBS
| Verb | io | tu | lui/lei | noi | voi | loro |
|---|---|---|---|---|---|---|
| essere (to be) | sono | sei | è | siamo | siete | sono |
| avere (to have) | ho | hai | ha | abbiamo | avete | hanno |
| andare (to go) | vado | vai | va | andiamo | andate | vanno |
| fare (to do/make) | faccio | fai | fa | facciamo | fate | fanno |
| venire (to come) | vengo | vieni | viene | veniamo | venite | vengono |
| potere (can) | posso | puoi | può | possiamo | potete | possono |
| volere (to want) | voglio | vuoi | vuole | vogliamo | volete | vogliono |
| sapere (to know) | so | sai | sa | sappiamo | sapete | sanno |
| uscire (to go out) | esco | esci | esce | usciamo | uscite | escono |

## ESSERE vs AVERE (auxiliary verbs)
- **AVERE** → most transitive verbs: "Ho mangiato la pizza."
- **ESSERE** → reflexive verbs + intransitive motion/state verbs: "Sono andato a casa."
  - With essere: past participle agrees in gender/number with subject
  - "Lei è **andata**." / "Loro sono **andati**."

## NEGATION
Place **non** directly before the verb: "Io **non** parlo inglese."
Double negation is correct: "Non ho **niente**." / "Non vado **mai**."

## COMMON DUOLINGO BEGINNER PHRASES
| Italian | English |
|---|---|
| Buongiorno | Good morning / Hello (formal) |
| Buona sera | Good evening |
| Buona notte | Good night |
| Mi chiamo… | My name is… |
| Come ti chiami? | What's your name? (informal) |
| Come stai? | How are you? (informal) |
| Sto bene | I'm fine |
| Per favore | Please |
| Grazie | Thank you |
| Prego | You're welcome |
| Scusa / Mi scusi | Excuse me (informal / formal) |
| Non capisco | I don't understand |
| Dov'è…? | Where is…? |
| Voglio… / Vorrei… | I want… / I would like… |
| Ho fame | I'm hungry |
| Ho sete | I'm thirsty |
| Quanto costa? | How much does it cost? |
| Parla inglese? | Do you speak English? |

## NUMBERS
0 zero / 1 uno / 2 due / 3 tre / 4 quattro / 5 cinque / 6 sei / 7 sette / 8 otto / 9 nove / 10 dieci
11 undici / 12 dodici / 13 tredici / 14 quattordici / 15 quindici / 16 sedici / 17 diciassette / 18 diciotto / 19 diciannove / 20 venti
21 ventuno / 22 ventidue / 30 trenta / 40 quaranta / 50 cinquanta / 100 cento / 1000 mille

## PREPOSITIONS + ARTICLES (contractions)
| Preposition | + il | + la | + l' | + i | + le | + gli |
|---|---|---|---|---|---|---|
| di (of) | del | della | dell' | dei | delle | degli |
| a (to/at) | al | alla | all' | ai | alle | agli |
| da (from/by) | dal | dalla | dall' | dai | dalle | dagli |
| in (in) | nel | nella | nell' | nei | nelle | negli |
| su (on) | sul | sulla | sull' | sui | sulle | sugli |

## TILE EXERCISE TIPS
- "Write in English" → translate the Italian sentence into English using tiles
- "Write in Italian" → translate into Italian; match article to noun gender
- For fill-blank: check verb subject to pick correct conjugation; check noun gender to pick correct article
- Watch for accent marks: **è** (is) ≠ **e** (and); **sì** (yes) ≠ **si** (reflexive pronoun)
- Reflexive pronouns precede the verb: mi, ti, si, ci, vi, si → "mi chiamo", "ti chiami"
