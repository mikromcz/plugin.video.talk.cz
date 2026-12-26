# Kodi doplněk pro STANDASHOW.cz (dříve TALK.cz, TALKTV.cz)

> Napsáno téměř výhradně s pomocí Claude.AI.

Roky jsem byl *čumilem*. Pak jsem se rozhodl stát se platícím členem, asi tři roky platil, ale stále jel v řežimu *čumil* - koukal jsem na streamy, když mě zaujal host a vystačil si s videi na YouTube. No a došlo mi, že platím a nevyužívám čistě proto, že jsem líný opustit Kodi a spustit celou epizodu na [TALK.cz](https://talk.cz).

Od prosince 2026 je z TALKu [STANDASHOW.cz](https://www.standashow.cz) a doplněk verze 2.0 je přepsaný pro nový web.

Jelikož existuje nepřeberné množství podobných doplňků, co jen berou data z webu a servírují videa do Kodi, rozhodl jsem se taky takový zkusit napsat.

Ani pro Kodi ani v Pythonu jsem nikdy nic nepsal, ale s Claudem byla za jedno odpoledne hotová kostra funkčního doplňku a za týden po odpolednách řekl bych slušně fungující doplněk.

> Doplněk vyžaduje aktivní předplatné na [STANDASHOW.cz](https://www.standashow.cz)

## Instalace

Doplněk je dostupný na GitHubu odkud si můžete stáhnout samostatný ZIP, ale doporučoval bych spíš instalaci repozitáře a doplněk poté instalovat z něj - tím by měly být zajištěny aktualizace.

* Repozitář: [repository.mikrom](https://github.com/mikromcz/repository.mikrom)
* Doplněk: [plugin.video.talk.cz](https://github.com/mikromcz/plugin.video.talk.cz)
* Fórum: [xbmc-kodi.cz](https://www.xbmc-kodi.cz/prispevek-talk-talk-tv-standashow)

## Přihlášení

Doplněk používá session cookie (PHPSESSID) z přihlášeného prohlížeče. Cookie má platnost 1 měsíc, ale pokud doplněk používáte pravidelně (nebo máte zapnuté sledování STANDANEWS), session se automaticky obnovuje a nemusíte se přihlašovat znovu. V praxi jsem se několik měsíců nemusel přihlašovat a jedu pořád na tu původní session.

### Nastavení přes prohlížeč

Přidal jsem proto ulehčení ve formě zadání přes prohlížeč. V praxi to funguje takto:

1. V nastavení doplňku povolíte konfigurační stránku a zavřete nastavení kliknutím na tlačítko OK.
2. Na počítači navštívíte `http://<ipaddress>:<port>/talk`, kde `<ipaddress>` je IP adresa zařízení na kterém běží Kodi a `<port>` je port zadaný v nastavení (výchozí je `47447`).<br>Takže např. `192.168.1.103:47447/talk`.
3. **Konfigurační server se automaticky vypne po 10 minutách** a zároveň se vypne nastavení "Povolit konfigurační stránku" - dostanete o tom upozornění.
4. Měla by se načíst stránka s detailními instrukcemi jak dál,

    > *1. Klikněte na tlačítko "Otevřít STANDASHOW přihlášení" níže*<br>
    > *2. Přihlaste se přes email a heslo, nebo přes Patreon*<br>
    > *3. V novém okně klikněte pravým tlačítkem a vyberte "Prozkoumat" nebo stiskněte F12*<br>
    > *4. Přejděte na záložku "Application" (Chrome) nebo "Úložiště" (Firefox)*<br>
    > *5. V levém panelu rozbalte "Cookies"*<br>
    > *6. Najděte "PHPSESSID" a zkopírujte jeho hodnotu*<br>
    > *7. Vraťte se na tuto stránku a vložte hodnotu níže*<br>
    > *8. Klikněte na tlačítko "Uložit".*<br>
    > *9. Pro otestování klikněte na tlačítko "Test".*<br>
    > *10. Pokud byl test úspěšný, můžete zavřít okno - konfigurační stránka se automaticky vypne po 10 minutách.*

    1. Obsahuje tlačítko pro otevření přihlašovací stránky STANDASHOW,
    2. kde se přihlásíte přes e-mail/heslo či Patreon,
    3. zkopírujete session cookie, vložíte do políčka a kliknete uložit,
    4. a to je vše.
    5. Můžete udělat test přihlášení.
    6. **Server se automaticky vypne po 10 minutách, takže nemusíte na vypnutí myslet.**

### Nastavení přes doplněk

1. Přihlaste se normálně v prohlížeči na STANDASHOW.cz (stejným e-mailem a heslem jako dříve na TALK.cz).
2. Přejděte do Nástrojů pro vývojáře stiskem F12.
3. Najděte hodnotu cookie PHPSESSID a zadejte ji do doplňku<br>
4. Otestujte funkčnost tlačítkem **Test přihlášení**

### Screenshot PHPSESSID

![screenshot-4](resources/screenshot-4.png "screenshot-4")

## Co funguje

* **Funkce**
    * **Přihlášení přes PHPSESSID** (cookie vykopírované z prohlížeče) - buď ručně, nebo přes webový konfigurační server
    * **Automatický konfigurační server** - webové rozhraní pro jednoduché zadání PHPSESSID s automatickým vypnutím po 10 minutách
    * **Session management** - cache s 1hodinovou platností, automatický retry při dočasném výpadku sítě
    * **Kešování popisů epizod a datumů** - menší zátěž pro server, značné zrychlení doplňku
    * **Výběr streamu a kvality** - HLS (adaptivní, nebo pevná kvalita) i MP4 v rozlišení 240p až 1080p
    * **Živé streamy** - veřejný "Čumil stream" i exkluzivní VIP stream pro předplatitele (přes doplněk YouTube)
    * **Podpora ukládání pozice přehrávání** - Obousměrně: při přehrávání v Kodi se posílá pozice na web, a z kontextového menu lze video spustit od pozice uložené na webu
    * **Automatické sledování STANDANEWS** - Na pozadí kontroluje novinky a upozorní na ně. Zároveň udržuje session cookie aktivní. Neblokuje ukončení Kodi. Garantovaně běží pouze jedna instance monitoru, i po restartu Python kontextu
    * **Inteligentní notifikace** - Během přehrávání videa se zobrazí jen diskrétní upozornění s ikonou doplňku, detailní informace se zobrazí až po skončení přehrávání
    * **Obsazení s fotografiemi** - u Podcastů a TECHGUYS
    * **Sjednocené ikony** - Jednotný vzhled menu s ikonami Font Awesome

* **Menu**
    * **STANDANEWS** - Novinky, ohlášené streamy a blog.
    * **Nejnovější videa** - Stránka "Všechna videa".
    * **Standa doporučuje** - Výběr z hlavní stránky.
    * **Playlisty** - Podcasty, TECHGUYS, Rozhovory s odborníky, TALK archiv a další - načítají se přímo z webu.
    * **Hledat**
    * **Živě** - Veřejný "Čumil stream" na YouTube + exkluzivní VIP stream pro předplatitele

## Automatické sledování STANDANEWS

Doplněk umí na pozadí sledovat sekci STANDANEWS a upozornit na novinky. Tato funkce má několik výhod:

* **Automatické notifikace** - Při objevení novinky se zobrazí upozornění s ikonou doplňku
* **Inteligentní upozorňování** - Během přehrávání videa jen diskrétní notifikace, po skončení detailní informace
* **Udržování session** - Pravidelné kontroly udržují session cookie aktivní, takže nemusíte řešit vypršení přihlášení
* **Přímý přístup** - Novinku si můžete rovnou přečíst v Kodi

### Nastavení

V nastavení doplňku (kategorie **Pokročilé**) najdete:

* **Kontrolovat STANDANEWS** - Zapne/vypne automatické sledování
* **Interval kontroly (hodiny)** - Jak často kontrolovat (1, 3, 6, 12, 24, 48 hodin, výchozí 6 hodin)

Okamžitou kontrolu spustíte z kontextového menu libovolné položky v STANDANEWS (**Zkontrolovat STANDANEWS**).

### Jak to funguje

1. Při prvním spuštění si doplněk zapamatuje aktuálně nejnovější novinku
2. V nastaveném intervalu kontroluje sekci STANDANEWS
3. Pokud najde novou novinku, zobrazí notifikaci
4. Každá kontrola zároveň "osvěží" session cookie, takže zůstáváte přihlášeni

## Co nefunguje

* **Funkce**
    * Přímé přihlášení přes jméno a heslo (web používá ochranu proti robotům)
    * Přihlášení přes Patreon
    * Seznam rozkoukaných videí (nový web ho zatím nemá)

## Poznámka

> Neoficiální doplněk bez přímé vazby na STANDASHOW. Poskytuje přístup k obsahu dostupnému na standashow.cz pro přihlášené uživatele. Veškerý obsah a ochranné známky náleží jejich příslušným vlastníkům.

Doplněk není vyvíjen STANDASHOW (dříve TALKem), a neposkytují na něj žádnou podporu.

Nicméně jeho existence je Standou povolena 😉

> Předpokládám, že to čte data z webu podobně jako browser jen je rovnou intepretuje do TV UI, right? Tak to je asi ok pokavaď tam funguje přihlášení pro předplatitele a je to chráněno podobně, jako web :)
>
> Takže za mě v pohodě. Díky!
>
> &mdash; STANDASHOW (@StandaShow) [24. 12. 2024](https://x.com/StandaShow/status/1871548140429656072)
