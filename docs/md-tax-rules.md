# Republica Moldova: regulile fiscale folosite de bot / Moldova: the tax rules the bot uses

Generat din `app/pfa/md/rules/<an>.json` cu `python -m app.pfa.md.rules.doc`. Nu edita de mână. / Generated from the rule data; do not edit by hand.

Data cercetării / research date: 2026-12-31.

**Metodă.** Reguli compilate din extrase de căutare, nu din textele primare (legis.md și sfs.md nu au fost deschise). C2 = același fapt în două sau mai multe extrase independente; C1 = un extras; UNCONFIRMED = nevăzut (de verificat în Codul fiscal nr. 1163/1997).

**Method.** Rules compiled from search-result extracts, not from the primary texts. C2 = the same fact in two or more independent extracts; C1 = one extract; UNCONFIRMED = not seen (to be checked against the Fiscal Code no. 1163/1997).

Nicio regulă de aici nu a fost verificată pe textul legii. O cifră „neconfirmat (null)” nu este folosită în niciun calcul: botul spune că cifra nu este confirmată. / No rule here was checked against the law text. A figure shown as "neconfirmat (null)" is used in no computation: the bot says the figure is not confirmed.

## Ce calculează botul pe regim / What the bot computes per regime

- **Antreprenor independent** (CF cap. 10^4): impozit unic pe venitul brut, lunar și cumulat; cota de bază până la plafon și cota superioară pe partea peste plafon; cât a rămas până la plafon; termenul de plată al fiecărei luni. Cheltuielile se notează și nu schimbă impozitul. Diferența AOAM nu se calculează.
- **Activitate independentă** (CF cap. 10^2): cota din vânzările brute cu minimul anual, prima AOAM redusă; CNAS nu se adaugă (nestabilit).
- **Patentă**: contribuția fixă CNAS pe lună și pe an (zero pentru pensionari și persoane cu dizabilități); taxa patentei și AOAM nu se calculează; fără total.
- **Întreprinzător individual**: venit minus cheltuieli cu document (la valoarea integrală, „de verificat”), scutirea personală, 12%, plus CNAS și AOAM fixe.
- **Fără formă înregistrată (CET18)**: 12% după scutirea personală și prima AOAM; pentru un angajat: 12% din tot venitul, fără AOAM.

Registru: sursele nu numesc un registru obligatoriu pentru aceste regimuri, deci botul ține un jurnal datat de încasări și plăți, ca evidență de lucru, nu ca formular oficial.

## Anul 2026 / Year 2026

Pachet fiscal: Legea nr. 318/2025 (MO 31.12.2025) [C1]. Pachetul fiscal pentru 2026. / The 2026 fiscal package.

### Impozitul pe venit / Income tax (2026)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Cota impozitului pe venit pentru persoane fizice | Income tax rate for individuals | 12% | CF art. 15 lit. a) | C2 (două sau mai multe extrase) | <https://taxsummaries.pwc.com/Moldova> |

### Scutiri personale / Personal exemptions (2026)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Scutirea personală, pe an | Personal exemption, per year | 29 700.00 lei | CF art. 33 alin. (1) | C2 (două sau mai multe extrase) | <https://monitorul.fisc.md/scutirile-personale-pentru-anul-2026-nu-au-fost-revizuite/> |
| Plafonul de venit impozabil de la care nu se mai acordă scutirea personală — Scutirea se acordă persoanelor cu venit impozabil anual sub 360.000 lei. Dacă exact 360.000 lei mai dă dreptul la scutire nu este confirmat. | Taxable-income cap from which the personal exemption is no longer given — The exemption is given to persons with yearly taxable income under 360,000 lei. Whether exactly 360,000 lei still qualifies is not confirmed. | 360 000.00 lei | CF art. 33 alin. (1) | C1 (un extras) ⚠ de verificat | <https://monitorul.fisc.md/scutirile-personale-pentru-anul-2026-nu-au-fost-revizuite/> |

### TVA / VAT (2026)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Pragul de înregistrare ca plătitor de TVA — Un proiect aprobat de Guvern l-ar ridica la 1.700.000 lei; adoptarea nu este confirmată. | VAT registration threshold — A government-approved draft would raise it to 1,700,000 lei; enactment not confirmed. | 1 500 000.00 lei | Legea nr. 318/2025; CF art. 112 | C2 (două sau mai multe extrase) | <https://kpmg.com/us/en/taxnewsflash/news/2026/02/moldova-increase-vat-registration-one-year-extension-exemption-smes.html> |

### Asigurări sociale (CNAS) / Social insurance (2026)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Contribuția fixă anuală CNAS (taxa fixă anuală a CAS) | CNAS fixed annual contribution | 22 878.00 lei | Legea BASS 2026 nr. 320/2025 | C2 (două sau mai multe extrase) | <https://monitorul.fisc.md/contributiile-de-asigurari-sociale-de-stat-obligatorii-in-suma-fixa-pentru-anul-2026/> |
| Contribuția fixă CNAS pe lună (1/12) | CNAS fixed contribution per month (1/12) | 1 906.50 lei | Legea BASS 2026 nr. 320/2025; scrisoarea CNAS nr. 4161 din 13.03.2026 | C2 (două sau mai multe extrase) | <https://monitorul.fisc.md/contributia-de-asigurari-sociale-achitata-de-catre-titularul-patentei/> |
| Contribuția fixă CNAS se plătește lunar, până pe 25 a lunii următoare — O singură sursă. | The CNAS fixed contribution is paid monthly, by the 25th of the following month — One source. | ziua 25 | Legea BASS (anexă); Ordinul CNAS 31-A din 18.02.2026 | C1 (un extras) ⚠ de verificat | <cnas.gov.md> |

### Asigurare medicală (AOAM) / Medical insurance (2026)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Prima AOAM în sumă fixă, integrală | AOAM fixed premium, full | 12 636.00 lei | Legea 1593/2002; Legea fondurilor AOAM | C2 (două sau mai multe extrase) | <https://logos-pres.md/noutati/asigurarea-de-sanatate-nu-a-crescut/> |
| Prima AOAM redusă cu 80% (comercianți independenți cu amănuntul), plătită până la 31 martie | AOAM premium reduced by 80% (independent retail traders), paid by 31 March | 2 527.00 lei | Legea 1593/2002 anexa nr. 2 | C1 (un extras) | <https://monitorul.fisc.md/valoarea-primei-de-asigurare-medicala-obligatorie-in-suma-fixa-pentru-anul-2026/> |
| Termenul pentru prima AOAM redusă: 31 martie; după el se datorează prima integrală | Deadline for the reduced AOAM premium: 31 March; after it the full premium is due | 03-31 | Legea 1593/2002 | C1 (un extras) | <https://monitorul.fisc.md/> |
| Alte trepte de reducere AOAM (50%, 55%) și categoria fiecărui regim — Nestabilit. | Other AOAM reduction tiers (50%, 55%) and which category each regime falls in — Not established. | — | Legea 1593/2002 anexa nr. 2 | UNCONFIRMED (de verificat) | — |
| Reducerea de 80% la prima AOAM plătită până la 31 martie se aplică și fondatorilor de întreprinderi individuale, titularilor de patentă și comercianților independenți — O singură sursă (comunicate CNAM pentru 2026). Dacă ești și angajat, scutirea de prima fixă nu este lămurită. | The 80% reduction of the AOAM premium paid by 31 March also applies to founders of individual enterprises, patent holders and independent retail traders — One source (CNAM communications for 2026). Whether an employee is exempt from the fixed premium is not settled. | — | Legea 1593/2002 anexa nr. 2 | C1 (un extras) ⚠ de verificat | <radiomoldova.md p/66940; moldpres.md (comunicat CNAM, 1 ianuarie)> |

### Valută / Currency (2026)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Veniturile în valută se recalculează în lei la cursul oficial BNM din ziua încasării — Din cunoștințe anterioare, nevăzut în sursă. Pentru antreprenorul independent SFS calculează singur impozitul din datele băncii: cifra de aici e o estimare. | Foreign-currency income is converted to lei at the BNM official rate of the day it is received — From prior knowledge, not seen in a source. For the independent entrepreneur the tax service computes the tax itself from bank data: the figure here is an estimate. | — | CF art. 21 alin. (4) | UNCONFIRMED (de verificat) | <https://www.bnm.md/> |

### Antreprenor independent (freelancer) / Independent entrepreneur (freelancer) (2026)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Regimul fiscal al antreprenorilor independenți (în vigoare de la 1 ianuarie 2026) | Tax regime of independent entrepreneurs (in force from 1 January 2026) | — | Legea nr. 228/2025; CF Titlul II cap. 10^4 | C2 (două sau mai multe extrase) | <https://www.contabilsef.md/regimul-fiscal-al-antreprenorilor-independenti> |
| Doar prestări de servicii, din lista închisă de circa 40 de domenii CAEM; comerțul nu intră — Lista domeniilor nu a fost obținută (de verificat). | Services only, from the closed list of about 40 CAEM fields; trade is not covered — The list of fields was not obtained (to be checked). | — | CF cap. 10^4 anexă / art. 69^26 | C2 (două sau mai multe extrase) ⚠ de verificat | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Impozit unic: cota până la plafon | Single tax: rate up to the ceiling | 15% | CF art. 69^25 | C2 (două sau mai multe extrase) | <https://www.spor.md/ghid-antreprenor-independent> |
| Plafonul anual de venit pentru cota de bază | Annual income ceiling for the base rate | 1 200 000.00 lei | CF art. 69^25 | C2 (două sau mai multe extrase) | <https://www.spor.md/ghid-antreprenor-independent> |
| Impozit unic: cota pentru partea de venit peste plafon | Single tax: rate on the part of income above the ceiling | 35% | CF art. 69^25 | C2 (două sau mai multe extrase) | <https://www.moldpres.md/eng/economy/law-of-freelancers-comes-into-effect-special-tax-regime-for-self-employed-work> |
| Baza: venitul brut din servicii, fără deducerea cheltuielilor și fără scutire personală | Base: gross income from services, no expense deduction and no personal exemption | — | CF art. 69^22, 69^24 | C1 (un extras) | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Impozitul unic acoperă impozitul pe venit, CNAS (BASS), CNAM (AOAM) și taxele locale | The single tax covers income tax, social insurance (CNAS), medical insurance (CNAM) and local taxes | — | CF cap. 10^4 | C2 (două sau mai multe extrase) | <https://freelance.mded.gov.md/en/> |
| Partea din impozitul unic virată la BASS (CNAS) | Share of the single tax sent to the social insurance budget | 53.3% | CF cap. 10^4 | C2 (două sau mai multe extrase) | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Partea din impozitul unic care este impozit pe venit — Sursele diferă la cifrele exacte. | Share of the single tax that is income tax — Sources differ on the exact figures. | 26.3% | CF cap. 10^4 | C1 (un extras) ⚠ de verificat | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Partea din impozitul unic pentru taxe locale — Sursele diferă la cifrele exacte. | Share of the single tax for local taxes — Sources differ on the exact figures. | 5% | CF cap. 10^4 | C1 (un extras) ⚠ de verificat | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Partea din impozitul unic virată în fondurile AOAM — Sursele diferă la cifrele exacte. | Share of the single tax sent to the medical insurance funds — Sources differ on the exact figures. | 15.4% | CF cap. 10^4 | C1 (un extras) ⚠ de verificat | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Diferența AOAM când partea AOAM din impozit este sub prima fixă — Existența diferenței este confirmată; suma de referință (12.636 sau 2.527 lei) și termenul nu sunt: nu se calculează. | AOAM top-up when the AOAM share of the tax is below the fixed premium — That a top-up exists is confirmed; the reference amount (12,636 or 2,527 lei) and the due date are not: nothing is computed. | **neconfirmat** (null) | CF cap. 10^4 (articol nevăzut) | UNCONFIRMED (de verificat) | <https://monitorul.fisc.md/antreprenorii-independenti--venitul-anual-necesar-pentru-acoperirea-sumei-fixe-stabilite-pentru-primele-aoam/> |
| SFS trimite avizul de plată până în ziua 10 a lunii următoare | The tax service sends the payment notice by the 10th of the following month | ziua 10 | CF cap. 10^4 (articol nevăzut) | C1 (un extras) | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Plata impozitului unic: până în ziua 25 a lunii următoare lunii de raportare | Single tax payment: by the 25th of the month after the reporting month | ziua 25 | CF cap. 10^4 (articol nevăzut) | C2 (două sau mai multe extrase) | <https://monitorul.fisc.md/avizului-de-plata-a-impozitului-unic-din-desfasurarea-activitatii-de-antreprenoriat-independent-publicat/> |
| Codul de clasificare bugetară pentru plată — Surse contradictorii (145162 și ECO 111130): folosește codul din avizul de plată. | Budget classification code for the payment — Conflicting sources (145162 and ECO 111130): use the code on the payment notice. | — | — | UNCONFIRMED (de verificat) | <https://www.contabilsef.md/in-atentia-antreprenorilor-independenti> |
| Fără contabilitate, fără declarații fiscale, fără rapoarte statistice: evidența o ține SFS | No accounting, no tax returns, no statistical reports: the tax service keeps the records | — | CF art. 69^22 | C2 (două sau mai multe extrase) | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Veniturile se încasează pe un cont curent dedicat (pot fi mai multe, în orice valută admisă) | Income must go to a dedicated current account (several may be held, in any allowed currency) | — | Legea nr. 228/2025 | C2 (două sau mai multe extrase) | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Echipamentul de casă și control este obligatoriu doar dacă încasezi numerar — O singură sursă. | Cash-register equipment (echipament de casă și control) is mandatory only if cash is accepted — One source. | — | CF cap. 10^4 | C1 (un extras) ⚠ de verificat | <https://freelance.mded.gov.md/en/> |
| Plătitorii din Moldova nu rețin impozitul de 12% la plățile către antreprenori independenți — Dedus din art. 90, nu citit în text. | Moldovan payers do not withhold the 12% on payments to independent entrepreneurs — Inferred from art. 90, not read in the text. | — | CF art. 90 (dedus) | C1 (un extras) ⚠ de verificat | <https://www.pwc.com/md/en/tla/tla2026/amendments-to-tax-legislation-and-other-normative-acts.html> |
| Legătura cu pragul de TVA și cu declarația CET18 — Negăsit. Prezumție: venitul sub impozitul unic este final și nu intră în CET18. | Interaction with the VAT threshold and with the CET18 return — Not found. Presumption: single-tax income is final and stays out of CET18. | — | — | UNCONFIRMED (de verificat) | — |
| Penalități pentru plata cu întârziere a avizului — Negăsit. | Penalties for paying the notice late — Not found. | — | — | UNCONFIRMED (de verificat) | — |

### Activitate independentă (comerț cu amănuntul) / Independent activity (retail trade) (2026)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Activitate independentă: regim simplificat pentru comerț cu amănuntul (fără mărfuri accizate), fără formă juridică | Independent activity: simplified regime for retail trade (no excise goods), without a legal form | — | CF Titlul II cap. 10^2 | C1 (un extras) | <https://monitorul.fisc.md/> |
| Cota: 1% din venit (vânzări brute) | Rate: 1% of income (gross sales) | 1% | CF cap. 10^2 (art. 69^11, număr de articol neconfirmat) | C1 (un extras) | <https://logos-pres.md/?p=92536> |
| Impozitul minim pe an | Minimum tax per year | 3 000.00 lei | CF cap. 10^2 (art. 69^11, număr de articol neconfirmat) | C1 (un extras) | <https://logos-pres.md/?p=92536> |
| Plafonul anual de venit — Ce se întâmplă peste plafon nu apare în sursele consultate. | Annual income ceiling — What happens above the ceiling is not in the sources consulted. | 1 200 000.00 lei | CF art. 69^10 (din cunoștințe anterioare) | UNCONFIRMED (de verificat) | — |
| Regimul se aplică doar comercianților înregistrați la SFS până la 1 iulie 2026; nu se mai fac înregistrări noi | The regime applies only to traders registered by 1 July 2026; no new registrations | 2026-07-01 | CF art. 69^13 alin. (3) | C2 (două sau mai multe extrase) | <https://monitorul.fisc.md/precizari-privind-aplicarea-regimului-fiscal-al-comerciantilor-independenti-dupa-1-iulie-2026/> |
| Darea de seamă AI17 și plata: până la 25 martie a anului următor | Annual return AI17 and payment: by 25 March of the following year | 03-25 | CF art. 69^12 (din cunoștințe anterioare) | UNCONFIRMED (de verificat) | — |
| Contribuția fixă anuală CNAS a comerciantului independent — O singură sursă. Nu se datorează de pensionari și persoane cu dizabilități; scutirea celor care sunt și angajați nu este lămurită. | CNAS fixed annual contribution of an independent retail trader — One source. Not due from pensioners and persons with disabilities; whether an employee is exempt is not settled. | 22 878.00 lei | Legea BASS 2026 nr. 320/2025, anexa pct. 1.6; Ordinul CNAS 31-A din 18.02.2026 | C1 (un extras) ⚠ de verificat | <https://monitorul.fisc.md/contributiile-de-asigurari-sociale-de-stat-obligatorii-in-suma-fixa-pentru-anul-2026/> |
| Echipament de casă și control obligatoriu; evidența se ține prin sistemul informațional „Activitate independentă” al SFS | Cash register required; records are kept through the tax service's "Activitate independentă" system | — | CF art. 69^13 | C1 (un extras) | <https://monitorul.fisc.md/> |

### Patentă de întreprinzător / Entrepreneur's patent (2026)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Patenta de întreprinzător | Entrepreneur's patent | — | Legea nr. 93/1998; Legea nr. 227/2025; Legea nr. 200/2025 | C1 (un extras) | <https://monitorul.fisc.md/legea-cu-privire-la-patenta-de-intreprinzator.-ce-modificari-vor-intra-in-vigoare-in-februarie-2026> |
| Taxa lunară a patentei, activitățile rămase și limita vânzărilor — Neobținute: nu se calculează. | Monthly patent fee, remaining activities and the sales limit — Not obtained: nothing is computed. | **neconfirmat** (null) | Legea nr. 93/1998 anexă | UNCONFIRMED (de verificat) | — |
| Titularul de patentă plătește contribuția fixă CNAS, cel puțin 1/12 pentru fiecare lună de valabilitate | A patent holder pays the CNAS fixed contribution, at least 1/12 per month of validity | — | Legea BASS 2026 nr. 320/2025; scrisoarea CNAS nr. 4161 din 13.03.2026 | C2 (două sau mai multe extrase) | <https://monitorul.fisc.md/contributia-de-asigurari-sociale-achitata-de-catre-titularul-patentei/> |
| Pensionarii și persoanele cu dizabilități (titulari de patentă) sunt scutiți de contribuția fixă CNAS | Pensioners and persons with disabilities (patent holders) are exempt from the CNAS fixed contribution | — | Legea BASS, anexă | C1 (un extras) | <https://monitorul.fisc.md/> |
| Prima AOAM a titularului de patentă, redusă cu 80%, plătită până la 31 martie — O singură sursă. | The patent holder's AOAM premium, reduced by 80%, paid by 31 March — One source. | 2 527.00 lei | Legea 1593/2002 anexa nr. 2 | C1 (un extras) ⚠ de verificat | <radiomoldova.md p/66940; moldpres.md (comunicat CNAM, 1 ianuarie)> |

### Întreprinzător individual (Î.I.) / Individual entrepreneur (Î.I.) (2026)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Întreprinzător individual: 12% din venitul impozabil anual (venit minus cheltuieli documentate ale activității), cu scutirile persoanei | Individual entrepreneur: 12% of annual taxable income (income minus documented business expenses), with the individual's exemptions | — | CF art. 15 lit. a) (articol neconfirmat) | C1 (un extras) | <https://particip.gov.md/ru/download_attachment/34715> |
| Limite de deductibilitate pe categorii de cheltuieli — Sursele consultate nu dau nicio limită: cheltuielile cu document se scad la valoarea integrală și se marchează „de verificat”. | Deductibility limits per kind of expense — The sources consulted give no limit: documented expenses are deducted at face value and marked to be checked. | — | CF Titlul II (cap. 3) | UNCONFIRMED (de verificat) | — |
| Regimul de 4% (IVAO) pentru întreprinzătorul individual — Probabil exclus prin art. 54^1 alin. (1); neconfirmat: nu se aplică aici. | The 4% small-business regime (IVAO) for an individual entrepreneur — Probably excluded by art. 54^1 alin. (1); unconfirmed: not applied here. | — | CF art. 54^1–54^4 (din cunoștințe anterioare) | UNCONFIRMED (de verificat) | <https://particip.gov.md/ru/download_attachment/34715> |
| Fondatorul întreprinderii individuale plătește contribuția fixă anuală CNAS — Scutirea fondatorului care este și angajat nu este lămurită. | The founder of an individual enterprise pays the CNAS fixed annual contribution — Whether a founder who is also an employee is exempt is not settled. | — | Legea BASS 2026 nr. 320/2025, anexa; Ordinul CNAS 31-A din 18.02.2026 | C1 (un extras) | <cnas.gov.md> |
| Fondatorul întreprinderii individuale: prima AOAM redusă cu 80% dacă este plătită până la 31 martie, prima integrală după — O singură sursă. | Founder of an individual enterprise: AOAM premium reduced by 80% if paid by 31 March, the full premium after — One source. | — | Legea 1593/2002 anexa nr. 2 | C1 (un extras) ⚠ de verificat | <radiomoldova.md p/66940; moldpres.md (comunicat CNAM, 1 ianuarie)> |
| Declarația anuală (UNIF21/DAJ) și plata: până la 25 martie a anului următor | Annual return (UNIF21/DAJ) and payment: by 25 March of the following year | 03-25 | CF art. 83 | UNCONFIRMED (de verificat) | — |
| Obligații contabile, e-Factura, echipament de casă — Neobținute: jurnalul de aici este o evidență de lucru. | Accounting duties, e-Factura, cash register — Not obtained: the journal here is a working record. | — | Legea contabilității nr. 287/2017 | UNCONFIRMED (de verificat) | — |

### Fără formă înregistrată (declar prin CET18) / No registered form (I file CET18) (2026)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Venitul din surse străine pentru muncă făcută în Moldova se declară în CET18, poziția C4 „Alte venituri impozabile” | Income from foreign sources for work done in Moldova is declared in CET18, position C4 "Other taxable income" | — | CF art. 14, 18; instrucțiunile CET18 | C1 (un extras) | <https://monitorul.fisc.md/reflectarea-in-cet18-a-venitului-primit-in-strainatate/> |
| 12% după scutirea personală; plătitorul străin nu reține, deci persoana declară și plătește | 12% after the personal exemption; a foreign payer withholds nothing, so the individual declares and pays | — | CF art. 15 lit. a), art. 33 | C2 (două sau mai multe extrase) | <https://taxsummaries.pwc.com/Moldova> |
| Scutirea personală folosită deja la un loc de muncă nu se mai aplică încă o dată: 12% din tot venitul — Dintr-un exemplu de calcul, nu dintr-un text de lege; de verificat pentru situația ta. | A personal exemption already used at a workplace is not applied again: 12% of all the income — From a worked example, not from a law text; to be checked for your situation. | — | CF art. 33 | C1 (un extras) ⚠ de verificat | — |
| CET18 și plata: până la 30 aprilie a anului următor | CET18 and payment: by 30 April of the following year | 04-30 | CF art. 83 alin. (4) | C2 (două sau mai multe extrase) | <https://logos-pres.md/noutati/veniturile-pot-fi-declarate-pana-la-30-aprilie/> |
| Pe venitul declarat prin CET18 nu se datorează contribuții CNAS — O singură sursă; articolul de lege nu a fost văzut. | No CNAS contribution is due on income declared through CET18 — One source; the article of law was not seen. | — | temei neidentificat în sursele consultate | C1 (un extras) ⚠ de verificat | — |
| Activitatea regulată fără înregistrare poate fi „desfășurare ilegală a activității de întreprinzător”; regimul antreprenorului independent a fost creat ca formă legală | Regular activity without registration may be "illegal entrepreneurial activity"; the independent-entrepreneur regime was created as the legal form | — | Cod contravențional art. 263; Cod penal art. 241 | UNCONFIRMED (de verificat) | — |
| Cine este deja asigurat medical (angajat sau asigurat de stat: pensionar, student etc.) nu mai cumpără prima AOAM | A person already medically insured (an employee, or insured by the State: pensioner, student and so on) does not buy the AOAM premium | — | Legea 1593/2002 | C1 (un extras) | — |
| Prima AOAM a unei persoane fără formă înregistrată și fără altă asigurare — Suma nu este lămurită: prima integrală este 12.636 lei; dacă intri în categoria cu reducere și plătești până la 31 martie, prima redusă este 2.527 lei. Nu se adaugă la total. | AOAM premium of a person with no registered form and no other insurance — The amount is not settled: the full premium is 12,636 lei; if you fall in the reduced category and pay by 31 March, the reduced premium is 2,527 lei. Not added to the total. | **neconfirmat** (null) | Legea 1593/2002 anexa nr. 2 | UNCONFIRMED (de verificat) | — |

### De verificat în 2026 / To be checked for 2026

29 din 62 reguli sunt marcate „de verificat”; 3 cifre sunt necunoscute (null) și nu intră în niciun calcul:

- `antreprenor.aoam_topup`: Diferența AOAM când partea AOAM din impozit este sub prima fixă (CF cap. 10^4 (articol nevăzut))
- `patenta.fees`: Taxa lunară a patentei, activitățile rămase și limita vânzărilor (Legea nr. 93/1998 anexă)
- `cet18.aoam`: Prima AOAM a unei persoane fără formă înregistrată și fără altă asigurare (Legea 1593/2002 anexa nr. 2)

## Anul 2027 / Year 2027

Pachet fiscal: Pachetul de politici fiscale și vamale pentru 2027 (număr de lege negăsit) [UNCONFIRMED]. Adoptat de Parlament în lectura a doua la 22 octombrie 2026; numărul legii și publicarea nu au fost găsite. Unde sursele au doar proiectul, valoarea este null și botul spune că cifra nu este confirmată. / Adopted by Parliament in second reading on 22 October 2026; the law number and publication were not found. Where the sources have only the draft, the value is null and the bot says the figure is not confirmed.

### Impozitul pe venit / Income tax (2027)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Cota impozitului pe venit pentru persoane fizice — Nicio schimbare raportată pentru 2027. | Income tax rate for individuals — No change reported for 2027. | 12% | CF art. 15 lit. a) | C1 (un extras) | <https://taxsummaries.pwc.com/Moldova> |

### Scutiri personale / Personal exemptions (2027)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Scutirea personală, pe an | Personal exemption, per year | 40 020.00 lei | CF art. 33 alin. (1) | C2 (două sau mai multe extrase) | <https://www.crowe.com/md/news/key-changes-and-implications-for-businesses> |
| Plafonul de venit impozabil de la care nu se mai acordă scutirea personală — Plafonul pentru 2027 nu a fost găsit: scutirea se aplică și se semnalează; cu un venit mare, impozitul real poate fi mai mare. | Taxable-income cap from which the personal exemption is no longer given — The 2027 cap was not found: the exemption is applied and flagged; with a high income the real tax may be higher. | **neconfirmat** (null) | CF art. 33 alin. (1) | UNCONFIRMED (de verificat) | — |

### TVA / VAT (2027)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Pragul de înregistrare ca plătitor de TVA — 1.500.000 lei în 2026; un proiect l-ar ridica la 1.700.000 lei. Valoarea pentru 2027 nu este confirmată. | VAT registration threshold — 1,500,000 lei in 2026; a draft would raise it to 1,700,000 lei. The 2027 value is not confirmed. | **neconfirmat** (null) | Legea nr. 318/2025; CF art. 112 | UNCONFIRMED (de verificat) | <https://kpmg.com/us/en/taxnewsflash/news/2026/02/moldova-increase-vat-registration-one-year-extension-exemption-smes.html> |

### Asigurări sociale (CNAS) / Social insurance (2027)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Contribuția fixă anuală CNAS (taxa fixă anuală a CAS) — Aproximativ +11% față de 2026 (circa 25.400 lei pe an); cifra exactă nu a fost găsită. | CNAS fixed annual contribution — About +11% on 2026 (about 25,400 lei a year); the exact figure was not found. | **neconfirmat** (null) | Legea BASS 2027 (număr negăsit) | UNCONFIRMED (de verificat) | <https://monitorul.fisc.md/legile-bugetare-pentru-anul-2027-au-fost-aprobate-in-lectura-a-doua/> |
| Contribuția fixă CNAS pe lună (1/12) — Aproximativ +11% față de 2026 (circa 25.400 lei pe an); cifra exactă nu a fost găsită. | CNAS fixed contribution per month (1/12) — About +11% on 2026 (about 25,400 lei a year); the exact figure was not found. | **neconfirmat** (null) | Legea BASS 2027 (număr negăsit) | UNCONFIRMED (de verificat) | <https://monitorul.fisc.md/legile-bugetare-pentru-anul-2027-au-fost-aprobate-in-lectura-a-doua/> |
| Contribuția fixă CNAS se plătește lunar, până pe 25 a lunii următoare — O singură sursă. | The CNAS fixed contribution is paid monthly, by the 25th of the following month — One source. | ziua 25 | Legea BASS (anexă); Ordinul CNAS 31-A din 18.02.2026 | C1 (un extras) ⚠ de verificat | <cnas.gov.md> |
| Opțiune pentru o taxă fixă CAS mai mare, cu toate prestațiile sociale, declarată prin forma TFMCAS27 (de la 1 ianuarie 2027) — Suma nu apare în sursele consultate. | Option for a higher fixed social contribution giving all social benefits, declared on form TFMCAS27 (from 1 January 2027) — The amount is not in the sources consulted. | — | ordin MF (număr negăsit) | C1 (un extras) | <https://monitorul.fisc.md/declararea-optiunii-pentru-aplicarea-taxei-fixe-anuale-a-cas-se-va-efectua-prin-depunerea-formei-tfmcas27/> |

### Asigurare medicală (AOAM) / Medical insurance (2027)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Prima AOAM în sumă fixă, integrală — Menținută la nivelul din 2026 (din proiectul de buget). | AOAM fixed premium, full — Kept at the 2026 level (from the budget draft). | 12 636.00 lei | Legea 1593/2002; Legea fondurilor AOAM 2027 | C2 (două sau mai multe extrase) | <https://monitorul.fisc.md/in-2027-marimea-primei-de-aoam-in-suma-fixa-va-fi-mentinuta-la-nivelul-anului-curent/> |
| Prima AOAM redusă cu 75% (comercianți independenți cu amănuntul), plătită până la 31 martie | AOAM premium reduced by 75% (independent retail traders), paid by 31 March | 3 160.00 lei | Legea 1593/2002 anexa nr. 2 | C1 (un extras) | <https://monitorul.fisc.md/valoarea-primei-de-asigurare-medicala-obligatorie-in-suma-fixa-pentru-anul-2026/> |
| Termenul pentru prima AOAM redusă: 31 martie; după el se datorează prima integrală | Deadline for the reduced AOAM premium: 31 March; after it the full premium is due | 03-31 | Legea 1593/2002 | C1 (un extras) | <https://monitorul.fisc.md/> |
| Alte trepte de reducere AOAM (50%, 55%) și categoria fiecărui regim — Nestabilit. | Other AOAM reduction tiers (50%, 55%) and which category each regime falls in — Not established. | — | Legea 1593/2002 anexa nr. 2 | UNCONFIRMED (de verificat) | — |
| Reducerea la prima AOAM plătită până la 31 martie se aplică și fondatorilor de întreprinderi individuale, titularilor de patentă și comercianților independenți — O singură sursă (comunicate CNAM pentru 2026). Dacă ești și angajat, scutirea de prima fixă nu este lămurită. | The reduction of the AOAM premium paid by 31 March also applies to founders of individual enterprises, patent holders and independent retail traders — One source (CNAM communications for 2026). Whether an employee is exempt from the fixed premium is not settled. | — | Legea 1593/2002 anexa nr. 2 | C1 (un extras) ⚠ de verificat | <radiomoldova.md p/66940; moldpres.md (comunicat CNAM, 1 ianuarie)> |

### Valută / Currency (2027)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Veniturile în valută se recalculează în lei la cursul oficial BNM din ziua încasării — Din cunoștințe anterioare, nevăzut în sursă. Pentru antreprenorul independent SFS calculează singur impozitul din datele băncii: cifra de aici e o estimare. | Foreign-currency income is converted to lei at the BNM official rate of the day it is received — From prior knowledge, not seen in a source. For the independent entrepreneur the tax service computes the tax itself from bank data: the figure here is an estimate. | — | CF art. 21 alin. (4) | UNCONFIRMED (de verificat) | <https://www.bnm.md/> |

### Antreprenor independent (freelancer) / Independent entrepreneur (freelancer) (2027)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Regimul fiscal al antreprenorilor independenți (în vigoare de la 1 ianuarie 2026) | Tax regime of independent entrepreneurs (in force from 1 January 2026) | — | Legea nr. 228/2025; CF Titlul II cap. 10^4 | C2 (două sau mai multe extrase) | <https://www.contabilsef.md/regimul-fiscal-al-antreprenorilor-independenti> |
| Doar prestări de servicii, din lista închisă de circa 40 de domenii CAEM; comerțul nu intră — Proiectul Ministerului Finanțelor (iunie 2026) propunea deschiderea regimului pentru orice activitate economică; nu se știe dacă a rămas în legea adoptată. | Services only, from the closed list of about 40 CAEM fields; trade is not covered — The Ministry of Finance draft (June 2026) proposed opening the regime to any economic activity; it is not known whether it survived into the adopted law. | — | CF cap. 10^4 anexă / art. 69^26 | UNCONFIRMED (de verificat) | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Impozit unic: cota până la plafon — Cota din 2026; proiectul pentru 2027 păstrează 15% până la plafon, dar legea adoptată nu a fost citită. | Single tax: rate up to the ceiling — The 2026 rate; the 2027 draft keeps 15% up to the ceiling, but the adopted law was not read. | 15% | CF art. 69^25 | UNCONFIRMED (de verificat) | <https://logos-pres.md/en/news/the-ministry-of-finance-is-proposing-changes-to-the-regulations-governing-freelancers/> |
| Plafonul anual de venit pentru cota de bază — Proiectul Ministerului Finanțelor (iunie 2026) propunea coborârea plafonului la 1.000.000 lei (1.200.000 în 2026); nu se știe dacă a rămas în legea adoptată. | Annual income ceiling for the base rate — The Ministry of Finance draft (June 2026) proposed lowering the ceiling to 1,000,000 lei (1,200,000 in 2026); it is not known whether it survived into the adopted law. | **neconfirmat** (null) | CF art. 69^25 | UNCONFIRMED (de verificat) | <https://logos-pres.md/en/news/the-ministry-of-finance-is-proposing-changes-to-the-regulations-governing-freelancers/> |
| Impozit unic: cota pentru partea de venit peste plafon — Proiectul Ministerului Finanțelor (iunie 2026) propunea reducerea cotei superioare de la 35% la 30%; nu se știe dacă a rămas în legea adoptată. | Single tax: rate on the part of income above the ceiling — The Ministry of Finance draft (June 2026) proposed cutting the upper rate from 35% to 30%; it is not known whether it survived into the adopted law. | **neconfirmat** (null) | CF art. 69^25 | UNCONFIRMED (de verificat) | <https://logos-pres.md/en/news/the-ministry-of-finance-is-proposing-changes-to-the-regulations-governing-freelancers/> |
| Baza: venitul brut din servicii, fără deducerea cheltuielilor și fără scutire personală | Base: gross income from services, no expense deduction and no personal exemption | — | CF art. 69^22, 69^24 | C1 (un extras) | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Impozitul unic acoperă impozitul pe venit, CNAS (BASS), CNAM (AOAM) și taxele locale | The single tax covers income tax, social insurance (CNAS), medical insurance (CNAM) and local taxes | — | CF cap. 10^4 | C2 (două sau mai multe extrase) | <https://freelance.mded.gov.md/en/> |
| Partea din impozitul unic virată la BASS (CNAS) | Share of the single tax sent to the social insurance budget | 53.3% | CF cap. 10^4 | C2 (două sau mai multe extrase) | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Partea din impozitul unic care este impozit pe venit — Sursele diferă la cifrele exacte. | Share of the single tax that is income tax — Sources differ on the exact figures. | 26.3% | CF cap. 10^4 | C1 (un extras) ⚠ de verificat | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Partea din impozitul unic pentru taxe locale — Sursele diferă la cifrele exacte. | Share of the single tax for local taxes — Sources differ on the exact figures. | 5% | CF cap. 10^4 | C1 (un extras) ⚠ de verificat | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Partea din impozitul unic virată în fondurile AOAM — Sursele diferă la cifrele exacte. | Share of the single tax sent to the medical insurance funds — Sources differ on the exact figures. | 15.4% | CF cap. 10^4 | C1 (un extras) ⚠ de verificat | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Diferența AOAM când partea AOAM din impozit este sub prima fixă — Existența diferenței este confirmată; suma de referință (12.636 sau 2.527 lei) și termenul nu sunt: nu se calculează. | AOAM top-up when the AOAM share of the tax is below the fixed premium — That a top-up exists is confirmed; the reference amount (12,636 or 2,527 lei) and the due date are not: nothing is computed. | **neconfirmat** (null) | CF cap. 10^4 (articol nevăzut) | UNCONFIRMED (de verificat) | <https://monitorul.fisc.md/antreprenorii-independenti--venitul-anual-necesar-pentru-acoperirea-sumei-fixe-stabilite-pentru-primele-aoam/> |
| SFS trimite avizul de plată până în ziua 10 a lunii următoare | The tax service sends the payment notice by the 10th of the following month | ziua 10 | CF cap. 10^4 (articol nevăzut) | C1 (un extras) | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Plata impozitului unic: până în ziua 25 a lunii următoare lunii de raportare | Single tax payment: by the 25th of the month after the reporting month | ziua 25 | CF cap. 10^4 (articol nevăzut) | C2 (două sau mai multe extrase) | <https://monitorul.fisc.md/avizului-de-plata-a-impozitului-unic-din-desfasurarea-activitatii-de-antreprenoriat-independent-publicat/> |
| Codul de clasificare bugetară pentru plată — Surse contradictorii (145162 și ECO 111130): folosește codul din avizul de plată. | Budget classification code for the payment — Conflicting sources (145162 and ECO 111130): use the code on the payment notice. | — | — | UNCONFIRMED (de verificat) | <https://www.contabilsef.md/in-atentia-antreprenorilor-independenti> |
| Fără contabilitate, fără declarații fiscale, fără rapoarte statistice: evidența o ține SFS | No accounting, no tax returns, no statistical reports: the tax service keeps the records | — | CF art. 69^22 | C2 (două sau mai multe extrase) | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Veniturile se încasează pe un cont curent dedicat (pot fi mai multe, în orice valută admisă) | Income must go to a dedicated current account (several may be held, in any allowed currency) | — | Legea nr. 228/2025 | C2 (două sau mai multe extrase) | <https://comert.chisinau.md/serviciu-presa/noutati/regimul-fiscal-al-antreprenorilor-independenti-prevederi-aplicabile-din-01-ianuarie-2026/> |
| Echipamentul de casă și control este obligatoriu doar dacă încasezi numerar — O singură sursă. | Cash-register equipment (echipament de casă și control) is mandatory only if cash is accepted — One source. | — | CF cap. 10^4 | C1 (un extras) ⚠ de verificat | <https://freelance.mded.gov.md/en/> |
| Plătitorii din Moldova nu rețin impozitul de 12% la plățile către antreprenori independenți — Dedus din art. 90, nu citit în text. | Moldovan payers do not withhold the 12% on payments to independent entrepreneurs — Inferred from art. 90, not read in the text. | — | CF art. 90 (dedus) | C1 (un extras) ⚠ de verificat | <https://www.pwc.com/md/en/tla/tla2026/amendments-to-tax-legislation-and-other-normative-acts.html> |
| Legătura cu pragul de TVA și cu declarația CET18 — Negăsit. Prezumție: venitul sub impozitul unic este final și nu intră în CET18. | Interaction with the VAT threshold and with the CET18 return — Not found. Presumption: single-tax income is final and stays out of CET18. | — | — | UNCONFIRMED (de verificat) | — |
| Penalități pentru plata cu întârziere a avizului — Negăsit. | Penalties for paying the notice late — Not found. | — | — | UNCONFIRMED (de verificat) | — |

### Activitate independentă (comerț cu amănuntul) / Independent activity (retail trade) (2027)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Activitate independentă: regim simplificat pentru comerț cu amănuntul (fără mărfuri accizate), fără formă juridică | Independent activity: simplified regime for retail trade (no excise goods), without a legal form | — | CF Titlul II cap. 10^2 | C1 (un extras) | <https://monitorul.fisc.md/> |
| Cota din venit (vânzări brute) — 1% în 2026; proiectul pentru 2027 ridică cota la 3%; adoptarea nu este confirmată. | Rate on income (gross sales) — 1% in 2026; the 2027 draft raises the rate to 3%; adoption not confirmed. | **neconfirmat** (null) | CF cap. 10^2 (art. 69^11, număr de articol neconfirmat) | UNCONFIRMED (de verificat) | <https://www.contabilsef.md/regimul-fiscal-al-comerciantilor-independent-revizuit-prin-politica-fiscala-2027> |
| Impozitul minim pe an — 3.000 lei în 2026; valoarea pentru 2027 nu apare în sursele consultate. | Minimum tax per year — 3,000 lei in 2026; the 2027 value is not in the sources consulted. | **neconfirmat** (null) | CF cap. 10^2 (art. 69^11, număr de articol neconfirmat) | UNCONFIRMED (de verificat) | <https://logos-pres.md/?p=92536> |
| Plafonul anual de venit — 1.200.000 lei (neconfirmat) în 2026; valoarea pentru 2027 nu apare în sursele consultate. | Annual income ceiling — 1,200,000 lei (unconfirmed) in 2026; the 2027 value is not in the sources consulted. | **neconfirmat** (null) | CF art. 69^10 (din cunoștințe anterioare) | UNCONFIRMED (de verificat) | — |
| Regimul se aplică doar comercianților înregistrați la SFS până la 1 iulie 2026; nu se mai fac înregistrări noi | The regime applies only to traders registered by 1 July 2026; no new registrations | 2026-07-01 | CF art. 69^13 alin. (3) | C2 (două sau mai multe extrase) | <https://monitorul.fisc.md/precizari-privind-aplicarea-regimului-fiscal-al-comerciantilor-independenti-dupa-1-iulie-2026/> |
| Darea de seamă AI17 și plata: până la 25 martie a anului următor | Annual return AI17 and payment: by 25 March of the following year | 03-25 | CF art. 69^12 (din cunoștințe anterioare) | UNCONFIRMED (de verificat) | — |
| Contribuția fixă anuală CNAS a comerciantului independent — Suma pentru 2027 nu a fost găsită. | CNAS fixed annual contribution of an independent retail trader — The 2027 amount was not found. | **neconfirmat** (null) | Legea BASS 2027 (număr negăsit) | UNCONFIRMED (de verificat) | — |
| Echipament de casă și control obligatoriu; evidența se ține prin sistemul informațional „Activitate independentă” al SFS | Cash register required; records are kept through the tax service's "Activitate independentă" system | — | CF art. 69^13 | C1 (un extras) | <https://monitorul.fisc.md/> |

### Patentă de întreprinzător / Entrepreneur's patent (2027)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Patenta de întreprinzător | Entrepreneur's patent | — | Legea nr. 93/1998; Legea nr. 227/2025; Legea nr. 200/2025 | C1 (un extras) | <https://monitorul.fisc.md/legea-cu-privire-la-patenta-de-intreprinzator.-ce-modificari-vor-intra-in-vigoare-in-februarie-2026> |
| Taxa lunară a patentei, activitățile rămase și limita vânzărilor — Neobținute: nu se calculează. | Monthly patent fee, remaining activities and the sales limit — Not obtained: nothing is computed. | **neconfirmat** (null) | Legea nr. 93/1998 anexă | UNCONFIRMED (de verificat) | — |
| Titularul de patentă plătește contribuția fixă CNAS, cel puțin 1/12 pentru fiecare lună de valabilitate — Regula din 2026; legea BASS 2027 nu a fost citită. | A patent holder pays the CNAS fixed contribution, at least 1/12 per month of validity — The 2026 rule; the 2027 social-insurance budget law was not read. | — | Legea BASS 2027 (număr negăsit) | UNCONFIRMED (de verificat) | <https://monitorul.fisc.md/contributia-de-asigurari-sociale-achitata-de-catre-titularul-patentei/> |
| Pensionarii și persoanele cu dizabilități (titulari de patentă) sunt scutiți de contribuția fixă CNAS | Pensioners and persons with disabilities (patent holders) are exempt from the CNAS fixed contribution | — | Legea BASS, anexă | C1 (un extras) | <https://monitorul.fisc.md/> |
| Prima AOAM a titularului de patentă, redusă, plătită până la 31 martie — Suma pentru 2027 nu a fost găsită pentru titularii de patentă. | The patent holder's AOAM premium, reduced, paid by 31 March — The 2027 amount was not found for patent holders. | **neconfirmat** (null) | Legea 1593/2002 anexa nr. 2 | UNCONFIRMED (de verificat) | — |
| Patenta se eliberează sau se prelungește doar dacă solicitantul a lucrat pe bază de patentă cel puțin 6 luni în ultimul an — Propunere; adoptarea nu este confirmată. | A patent is issued or renewed only if the applicant worked under a patent for at least 6 months in the past year — A proposal; adoption not confirmed. | — | proiect de modificare a Legii nr. 93/1998 | UNCONFIRMED (de verificat) | <https://logos-pres.md/?p=92536> |

### Întreprinzător individual (Î.I.) / Individual entrepreneur (Î.I.) (2027)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Întreprinzător individual: 12% din venitul impozabil anual (venit minus cheltuieli documentate ale activității), cu scutirile persoanei | Individual entrepreneur: 12% of annual taxable income (income minus documented business expenses), with the individual's exemptions | — | CF art. 15 lit. a) (articol neconfirmat) | C1 (un extras) | <https://particip.gov.md/ru/download_attachment/34715> |
| Limite de deductibilitate pe categorii de cheltuieli — Sursele consultate nu dau nicio limită: cheltuielile cu document se scad la valoarea integrală și se marchează „de verificat”. | Deductibility limits per kind of expense — The sources consulted give no limit: documented expenses are deducted at face value and marked to be checked. | — | CF Titlul II (cap. 3) | UNCONFIRMED (de verificat) | — |
| Regimul de 4% (IVAO) pentru întreprinzătorul individual — Probabil exclus prin art. 54^1 alin. (1); neconfirmat: nu se aplică aici. | The 4% small-business regime (IVAO) for an individual entrepreneur — Probably excluded by art. 54^1 alin. (1); unconfirmed: not applied here. | — | CF art. 54^1–54^4 (din cunoștințe anterioare) | UNCONFIRMED (de verificat) | <https://particip.gov.md/ru/download_attachment/34715> |
| Fondatorul întreprinderii individuale plătește contribuția fixă anuală CNAS — Scutirea fondatorului care este și angajat nu este lămurită. | The founder of an individual enterprise pays the CNAS fixed annual contribution — Whether a founder who is also an employee is exempt is not settled. | — | Legea BASS (anexă); Ordinul CNAS 31-A din 18.02.2026 | C1 (un extras) | <cnas.gov.md> |
| Fondatorul întreprinderii individuale: prima AOAM redusă dacă este plătită până la 31 martie, prima integrală după — O singură sursă. | Founder of an individual enterprise: AOAM premium reduced if paid by 31 March, the full premium after — One source. | — | Legea 1593/2002 anexa nr. 2 | C1 (un extras) ⚠ de verificat | <radiomoldova.md p/66940; moldpres.md (comunicat CNAM, 1 ianuarie)> |
| Declarația anuală (UNIF21/DAJ) și plata: până la 25 martie a anului următor | Annual return (UNIF21/DAJ) and payment: by 25 March of the following year | 03-25 | CF art. 83 | UNCONFIRMED (de verificat) | — |
| Obligații contabile, e-Factura, echipament de casă — Neobținute: jurnalul de aici este o evidență de lucru. | Accounting duties, e-Factura, cash register — Not obtained: the journal here is a working record. | — | Legea contabilității nr. 287/2017 | UNCONFIRMED (de verificat) | — |

### Fără formă înregistrată (declar prin CET18) / No registered form (I file CET18) (2027)

| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |
|---|---|---|---|---|---|
| Venitul din surse străine pentru muncă făcută în Moldova se declară în CET18, poziția C4 „Alte venituri impozabile” | Income from foreign sources for work done in Moldova is declared in CET18, position C4 "Other taxable income" | — | CF art. 14, 18; instrucțiunile CET18 | C1 (un extras) | <https://monitorul.fisc.md/reflectarea-in-cet18-a-venitului-primit-in-strainatate/> |
| 12% după scutirea personală; plătitorul străin nu reține, deci persoana declară și plătește | 12% after the personal exemption; a foreign payer withholds nothing, so the individual declares and pays | — | CF art. 15 lit. a), art. 33 | C2 (două sau mai multe extrase) | <https://taxsummaries.pwc.com/Moldova> |
| Scutirea personală folosită deja la un loc de muncă nu se mai aplică încă o dată: 12% din tot venitul — Dintr-un exemplu de calcul, nu dintr-un text de lege; de verificat pentru situația ta. | A personal exemption already used at a workplace is not applied again: 12% of all the income — From a worked example, not from a law text; to be checked for your situation. | — | CF art. 33 | C1 (un extras) ⚠ de verificat | — |
| CET18 și plata: până la 30 aprilie a anului următor | CET18 and payment: by 30 April of the following year | 04-30 | CF art. 83 alin. (4) | C2 (două sau mai multe extrase) | <https://logos-pres.md/noutati/veniturile-pot-fi-declarate-pana-la-30-aprilie/> |
| Pe venitul declarat prin CET18 nu se datorează contribuții CNAS — O singură sursă; articolul de lege nu a fost văzut. | No CNAS contribution is due on income declared through CET18 — One source; the article of law was not seen. | — | temei neidentificat în sursele consultate | C1 (un extras) ⚠ de verificat | — |
| Activitatea regulată fără înregistrare poate fi „desfășurare ilegală a activității de întreprinzător”; regimul antreprenorului independent a fost creat ca formă legală | Regular activity without registration may be "illegal entrepreneurial activity"; the independent-entrepreneur regime was created as the legal form | — | Cod contravențional art. 263; Cod penal art. 241 | UNCONFIRMED (de verificat) | — |
| Cine este deja asigurat medical (angajat sau asigurat de stat: pensionar, student etc.) nu mai cumpără prima AOAM | A person already medically insured (an employee, or insured by the State: pensioner, student and so on) does not buy the AOAM premium | — | Legea 1593/2002 | C1 (un extras) | — |
| Prima AOAM a unei persoane fără formă înregistrată și fără altă asigurare — Suma nu este lămurită: prima integrală este 12.636 lei (2027); dacă intri în categoria cu reducere și plătești până la 31 martie, prima redusă este neconfirmată pentru 2027. Nu se adaugă la total. | AOAM premium of a person with no registered form and no other insurance — The amount is not settled: the full premium is 12,636 lei; if you fall in the reduced category and pay by 31 March, the reduced premium is not confirmed for 2027. Not added to the total. | **neconfirmat** (null) | Legea 1593/2002 anexa nr. 2 | UNCONFIRMED (de verificat) | — |

### De verificat în 2027 / To be checked for 2027

39 din 64 reguli sunt marcate „de verificat”; 14 cifre sunt necunoscute (null) și nu intră în niciun calcul:

- `exemption.income_cap`: Plafonul de venit impozabil de la care nu se mai acordă scutirea personală (CF art. 33 alin. (1))
- `vat.threshold`: Pragul de înregistrare ca plătitor de TVA (Legea nr. 318/2025; CF art. 112)
- `cnas.fixed_annual`: Contribuția fixă anuală CNAS (taxa fixă anuală a CAS) (Legea BASS 2027 (număr negăsit))
- `cnas.fixed_monthly`: Contribuția fixă CNAS pe lună (1/12) (Legea BASS 2027 (număr negăsit))
- `antreprenor.ceiling`: Plafonul anual de venit pentru cota de bază (CF art. 69^25)
- `antreprenor.upper_rate`: Impozit unic: cota pentru partea de venit peste plafon (CF art. 69^25)
- `antreprenor.aoam_topup`: Diferența AOAM când partea AOAM din impozit este sub prima fixă (CF cap. 10^4 (articol nevăzut))
- `activ_indep.rate`: Cota din venit (vânzări brute) (CF cap. 10^2 (art. 69^11, număr de articol neconfirmat))
- `activ_indep.minimum`: Impozitul minim pe an (CF cap. 10^2 (art. 69^11, număr de articol neconfirmat))
- `activ_indep.ceiling`: Plafonul anual de venit (CF art. 69^10 (din cunoștințe anterioare))
- `activ_indep.cnas`: Contribuția fixă anuală CNAS a comerciantului independent (Legea BASS 2027 (număr negăsit))
- `patenta.fees`: Taxa lunară a patentei, activitățile rămase și limita vânzărilor (Legea nr. 93/1998 anexă)
- `patenta.aoam_tier`: Prima AOAM a titularului de patentă, redusă, plătită până la 31 martie (Legea 1593/2002 anexa nr. 2)
- `cet18.aoam`: Prima AOAM a unei persoane fără formă înregistrată și fără altă asigurare (Legea 1593/2002 anexa nr. 2)
