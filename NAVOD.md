# Hlídač last minute business letenek: návod ke zprovoznění

Hlídač běží zdarma na GitHubu, a to každých 6 hodin. Při každém běhu:

1. Zeptá se Google Flights (přes službu SerpApi) na zpáteční letenky v business třídě z PRG, MUC, FRA, DRS a LEJ.
2. Nechá jen nabídky, které splňují všechny podmínky:
   - letí jen Emirates, Lufthansa, Qatar Airways, Etihad nebo Singapore Airlines,
   - cena je nejvýš 40 000 Kč,
   - let tam trvá aspoň 5 hodin,
   - celá cesta je v business třídě.
3. Pošle e-mail o každé nové akci. Stejná nabídka přijde znovu jen tehdy, když zlevní aspoň o 5 %.
4. Aktualizuje webový přehled nabídek.

Zprovoznění zabere asi 20 minut. Potřebujete 3 účty, všechny jsou zdarma.

---

## Krok 1: SerpApi (zdroj cen)

1. Jděte na https://serpapi.com a klikněte na **Register**.
2. Ověřte e-mail a telefon.
3. V části **Your Account → API Key** zkopírujte klíč (dlouhý řetězec znaků). Uložte si ho na později.

Bezplatný tarif má omezený počet hledání za měsíc (zhruba 100 až 250, aktuální číslo najdete na serpapi.com/pricing). Hlídač je proto výchozím nastavením šetrný: 2 hledání každých 6 hodin, tedy asi 240 za měsíc. Víc najdete v kroku 6.

## Krok 2: Resend (odesílání e-mailů)

1. Jděte na https://resend.com a zaregistrujte se **e-mailem applezena@gmail.com**. To je důležité: bez vlastní domény posílá Resend e-maily jen na adresu, se kterou jste se registroval.
2. Vlevo klikněte na **API Keys → Create API Key**, zvolte oprávnění *Sending access* a klíč zkopírujte.

Zdarma je 3 000 e-mailů měsíčně, to bohatě stačí.

*Alternativa:* Gmail. Ve svém Google účtu zapněte dvoufázové ověření a vytvořte si **heslo aplikace** (myaccount.google.com → Zabezpečení → Hesla aplikací). Místo `RESEND_API_KEY` pak nastavíte tajemství `SMTP_HOST` = `smtp.gmail.com`, `SMTP_USER` = vaše gmailová adresa a `SMTP_PASSWORD` = heslo aplikace.

## Krok 3: GitHub (kde hlídač běží)

1. Zaregistrujte se na https://github.com.
2. Vpravo nahoře klikněte na **+ → New repository**.
   - Název: `letenky-hlidac`
   - Viditelnost: **Public**. Webový přehled je zdarma jen u veřejného repozitáře. E-mail ani klíče v něm vidět nejsou, ty jsou schované v tajemstvích.
   - Klikněte na **Create repository**.
3. Na další stránce klikněte na odkaz **uploading an existing file** a přetáhněte do okna **všechny soubory a složky** z balíčku hlidače, včetně složky `.github`. Potvrďte tlačítkem **Commit changes**.
   - Pozor: složka `.github` začíná tečkou a na Macu i ve Windows bývá skrytá. Zobrazíte ji takto:
     - Mac: ve Finderu stiskněte Cmd+Shift+. (tečka).
     - Windows: v Průzkumníku zvolte Zobrazit → Skryté položky.

## Krok 4: Vložení klíčů (tajemství)

V repozitáři otevřete **Settings → Secrets and variables → Actions → New repository secret** a postupně přidejte:

| Název | Hodnota |
|---|---|
| `SERPAPI_KEY` | klíč ze SerpApi |
| `RESEND_API_KEY` | klíč z Resend |
| `ALERT_EMAIL` | `applezena@gmail.com` |

## Krok 5: Spuštění

1. **Webový přehled:** otevřete Settings → Pages. U *Source* zvolte *Deploy from a branch*, větev `main` a složku `/docs`, pak **Save**. Za minutu bude přehled na adrese `https://VASE-JMENO.github.io/letenky-hlidac/`.
2. **Zkušební e-mail:** otevřete záložku **Actions** → *Hlídač letenek* → **Run workflow**, zaškrtněte *Jen poslat zkušební e-mail* a spusťte. Do pár minut by měl přijít e-mail. Pokud nepřijde, podívejte se i do spamu.
3. **První hledání:** totéž, jen bez zaškrtnutí. Od teď se hlídač spouští sám každých 6 hodin.

Když něco selže, GitHub vám pošle e-mail a v záložce Actions uvidíte červený křížek. Po kliknutí na něj se zobrazí, co se stalo.

## Krok 6: Úpravy (soubor `config.json`)

Soubor upravíte přímo na GitHubu: klikněte na něj a potom na ikonu tužky.

- `max_price_czk`: cenový limit (teď 40000).
- `min_outbound_minutes`: minimální délka letu tam v minutách (300 = 5 h).
- `departure_in_days`: za kolik dní od dneška se má odlétat (teď za 7, 14 a 21 dní).
- `stay_nights`: kolik nocí zůstat (teď 7 a 10).
- `destinations`: seznam cílů. Teď je jich 26, od Malediv přes Asii a Blízký východ po Ameriku.
- `searches_per_run`: počet hledání při jednom běhu.

**Jak rychle hlídač projde celý svět?** Kombinací (cíl × datum × délka pobytu) je teď 26 × 3 × 2 = 156. Hlídač pokaždé vezme ty, které hledal nejdéle před tím.

| Tarif SerpApi | Nastavení | Celý svět projde za |
|---|---|---|
| zdarma | 2 hledání / běh, běh co 6 h | asi 20 dní |
| placený (≈ 5 000 hledání / měs.) | 20 hledání / běh, běh co 3 h | asi 1 den |

Pro opravdu last minute akce doporučuji placený tarif, nebo zmenšit seznam cílů na ty nejzajímavější. Interval spouštění se mění v souboru `.github/workflows/hlidac.yml` na řádku `cron`.

## Dobré vědět

- Ceny pocházejí z Google Flights v okamžiku hledání a za pár hodin už mohou být jiné. E-mail proto obsahuje odkaz, přes který si cenu před nákupem ověříte.
- Jedno hledání pokryje všech 5 letišť najednou.
- Z Drážďan a Lipska se vždycky přestupuje, většinou ve Frankfurtu nebo Mnichově, a takový přípoj musí být taky od povolené aerolinky.
- Vyzkoušení na vlastním počítači: `python hlidac.py --demo` použije ukázková data a e-maily uloží do složky `outbox/`.
