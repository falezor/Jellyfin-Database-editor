# jf_browser — dokumentacja projektu

Stan na 31 grudnia 2026, **wersja 1.0.5** (lokalne repo git).

Pliki programu:

```
jf_browser.py   # logika i serwer (wejście)
i18n.py         # tłumaczenia (pl, en, de, fr, es, ru, it, nl)
win_elevation.py # jednorazowy pomocnik UAC dla Windows
ui/index.html   # interfejs (HTML + CSS + JS)
```

Przy pakowaniu (PyInstaller) katalog `ui/` trzeba dołączyć przez `--add-data "ui;ui"` (Windows) lub `--add-data "ui:ui"` (Linux); program szuka go obok siebie albo w `sys._MEIPASS`.

## 1. Cel

Przeglądarka i czyszczarka bazy `jellyfin.db` (SQLite) działająca w przeglądarce. Program służy do:

- przeglądania bibliotek (filmy, seriale i inne typy) wprost z bazy, także przy wyłączonym Jellyfinie,
- wykrywania wpisów-sierot: brakujących plików, odmontowanych dysków, duplikatów i folderów odpiętych od bibliotek,
- bezpiecznego usuwania takich wpisów (tylko z `BaseItems`), bez ruszania plików mediów,
- zatrzymywania/uruchamiania Jellyfina i podmiany bazy z kopią zapasową,
- prowadzenia **historii uploadów** z możliwością przywrócenia dowolnej zapisanej wersji.

Powód powstania: Jellyfin 10.10+ potrafi nie usunąć martwego wpisu (błąd `FOREIGN KEY constraint failed`), a taki wpis blokuje ponowne dodanie plików. Wcześniej robiono to ręcznie poleceniami `sqlite3`.

Program **nie modyfikuje plików mediów** i nie dotyka oryginalnej bazy poza przyciskami Upload/Revert.

### Wymiana backupów z Cockpitem

W **Historii** wybierz **Eksportuj .jfbackup** przy zapisanej kopii.
Program zapisze plik w głównym folderze backupów i wyświetli ścieżkę.
Wtyczka Cockpit od wersji 0.9.1 pozwala go wczytać przez **Importuj backup**.
W drugą stronę użyj eksportu we wtyczce i wybierz **Historia → Importuj backup**
w aplikacji. Zaimportowany plik pojawi się na liście ręcznych kopii.
Przywrócenie wymaga osobnego potwierdzenia. Ścieżki do mediów nie są konwertowane.

Plik zawiera pełną bazę, w tym prywatne dane kont. Nie jest zaszyfrowany.
Suma SHA-256 wykrywa uszkodzenia. Importuj tylko pliki z zaufanego źródła.

### Naprawa bazy

Otwórz kopię roboczą i wybierz **Naprawa bazy**. Przycisk **?** obok wyświetla opis.
Skan pokazuje naruszenia kluczy obcych, stan systemowego rekordu `PLACEHOLDER` i liczbę osieroconych wpisów `UserData`.
Domyślnie zaznaczone są dostępne opcje przywrócenia brakującego rekordu oraz usunięcia osieroconej historii.
**Usunięcie kasuje postęp i status obejrzenia tych wpisów.** Przy wysyłaniu takiej naprawy backup jest obowiązkowy.

Zamiast usuwania możesz eksperymentalnie odzyskać historię jednoznacznie dopasowanych odcinków.
Dopasowanie wymaga zgodności IMDb, TVDB, sezonu i odcinka. Konflikty i duplikaty są pomijane.
Naprawa nie przywraca filmów ani odcinków. Sprawdź podsumowanie i zatwierdź zmiany na kopii.
Wyślij je osobno przez **Upload**. Pozostałe naruszenia wymagają osobnej analizy.

## 2. Wymagania i uruchomienie

Wydania dla Windows obsługują Windows 10 i 11 w architekturze x64. Dostępne są instalatory online i offline oraz wersja przenośna ZIP.

Do uruchomienia programu ze źródeł na Linuksie potrzebne są poniższe składniki.

- Python 3 z Pillow i cryptography (`python3 -m pip install Pillow cryptography`), Linux (wykrywanie dysków korzysta z `/proc` i `/etc/fstab`).
- Przeglądarka graficzna.

```bash
sudo systemctl stop jellyfin      # zalecane przed edycją (program i tak o to zapyta)
sudo python3 jf_browser.py
# adres: http://127.0.0.1:8099
```

Bez uprawnień do bazy program startuje mimo to (ekran konfiguracji/„Nie wczytano bazy"), a uprawnienia można włączyć w UI hasłem sudo.

**Platformy:** tryb ADMIN (sudo) dotyczy Linuksa i jest tam opcjonalny. **Windows** nie używa sudo — program działa jako LIMITED, a operacje wymagające administratora (usługa Jellyfina, zapis chronionej bazy, `.bak`) uruchamiają jednorazowy pomocnik przez UAC. Przycisk ADMIN pozostaje wyłączony; serwer nadal odrzuca `POST /api/priv {action:enable}`. **macOS** korzysta z WebKit. Wybierz obraz DMG lub instalator PKG odpowiedni dla procesora Apple lub Intel.

**Windows — różnice:** systemowe okno wyboru pliku nie wymaga sudo (osobny proces Tk z ukrytą konsolą), „Wczytaj bazę z innej ścieżki" otwiera okno w aplikacji (Enter = OK, Esc = anuluj), a anulowanie wyboru pliku nie blokuje interfejsu. Domyślna propozycja ścieżki jest dobierana wg systemu (`C:\...` na Windows, `/...` na Linuksie), a nie z bieżącego wpisu. Ścieżka w formacie innego systemu (np. `/var/...` na Windows) jest odrzucana czytelnym komunikatem zamiast próby otwarcia ścieżki względnej; dotyczy to także `--db` — taka ścieżka jest pomijana i używana jest domyślna platformy. Komunikaty o braku bazy pokazują więc ścieżkę w formacie bieżącego systemu. Domyślne bazy: `%ProgramData%\Jellyfin\Server\data\jellyfin.db` i `%LOCALAPPDATA%\jellyfin\data\jellyfin.db`. Sterowanie usługą Jellyfina działa przez usługę Windows (`JellyfinServer` lub wykryta usługa Jellyfin); przyciski start/stop używają pomocnika UAC, gdy użytkownik nie ma bezpośrednich uprawnień.

**Windows EXE:** paczka `..._windows` otwiera interfejs w natywnym oknie WebView2, gdy runtime jest dostępny; bez WebView2/pywebview uruchamia przeglądarkę i małe okno sterowania. Zamknięcie okna zatrzymuje lokalny serwer.

Gdy brakuje WebView2, instalator Windows pokazuje opcjonalne pole wyboru. Wariant online pobiera oficjalny bootstrapper Microsoftu bez otwierania konsoli. Strona instalacji pokazuje etapy pobierania, weryfikacji podpisu i instalacji. Wariant offline x64 zawiera Microsoft WebView2 Standalone Runtime i działa bez internetu. Gdy Runtime jest niedostępny, aplikacja korzysta z przeglądarki.

### Flagi

| Flaga | Domyślnie | Znaczenie |
|---|---|---|
| `--db` | automatycznie | ścieżka bazy: podana → `db_path` z configu → wykryta domyślna → domyślna platformy; ścieżka w formacie innego systemu jest pomijana (z ostrzeżeniem w konsoli) i używana jest domyślna platformy |
| `--host` | `127.0.0.1` | adres nasłuchu. Poza localhost wymagane HTTPS, adres IPv4 i logowanie |
| `--port` | `8099` | port; zajęty → kolejne (do +9) |
| `--no-browser` | wyłączone | nie otwieraj przeglądarki |
| `--jf-service` | wykrywane | `systemd:nazwa`, `docker:nazwa_kontenera` albo `windows:JellyfinServer` |
| `--jf-port` | z `network.xml` / 8096 | port HTTP Jellyfina, tylko ta sesja |
| `--no-service-check` | wyłączone | nie blokuj Upload, gdy Jellyfin działa |

### Zmienne środowiskowe

| Zmienna | Znaczenie |
|---|---|
| `JF_BROWSER_CONFIG` | ścieżka pliku ustawień |
| `JF_SUDO_CMD` | zamiennik `sudo` (testy) |
| `JF_FORCE_LIMITED` | udaje brak roota (testy) |
| `APPIMAGE` | używana do ustalenia katalogu programu w AppImage |

Otwieranie przeglądarki: tylko graficzna, przez `xdg-open`, gdy jest `DISPLAY`/`WAYLAND_DISPLAY`; pod `sudo` jako `SUDO_USER`. W razie niepowodzenia wypisywany jest adres.

## 3. Folder danych (instalator) i układ plików

Przy pierwszym uruchomieniu (brak `data_dir` w ustawieniach) pokazuje się **okno konfiguracji** — nie da się go pominąć:

- domyślna propozycja: **katalog programu** (`APPIMAGE` → folder pliku AppImage, PyInstaller/EXE → folder `sys.executable`, skrypt → folder `jf_browser.py`), a gdy niezapisywalny → `~/JellyfinDBeditor`,
- wybór przez systemowe okno folderu (`/api/pickdir`),
- walidacja: odrzuca katalog główny dysku (`D:\`, `/`) i katalog domowy; pozwala utworzyć nowy folder; sprawdza prawo zapisu,
- po zapisie tworzy strukturę i zapisuje `data_dir` w ustawieniach,
- **wykrywa domyślne bazy Jellyfina** (Windows: `%ProgramData%\Jellyfin\Server\data`, `%LOCALAPPDATA%\jellyfin\data`, `%APPDATA%\Jellyfin\Server\data`; Linux: `/var/lib/jellyfin/data`, `/config/data`, `/data`, `~/jellyfin/data`, folder programu) i pokazuje, czy którąś znaleziono,
- pozwala **wskazać plik `jellyfin.db`** (ścieżka lub okno systemowe); wybór zapisywany jest jako `db_path` w configu i używany do automatycznego wczytania przy kolejnych startach (także gdy baza leży poza standardowym folderem, np. na Windows z własnym folderem danych),
- jeśli szybki odczyt read-only nie widzi `BaseItems` z powodu uprawnień do `-wal`/`-shm`, blokady lub błędu I/O, ścieżka jest przyjmowana i weryfikowana ponownie przy tworzeniu kopii roboczej (ten sam mechanizm co „Odśwież z oryginału”); prawdziwy plik SQLite spoza Jellyfina nadal jest odrzucany.

```
<data_dir>/
  tmp/
    jfdb_XXXX/            # kopia robocza bieżącej sesji (usuwana przy wyjściu)
      orig/jellyfin.db    # nietknięty snapshot oryginału
      work.db             # kopia robocza — tu działają usunięcia
  history/
    index.json            # metadane wpisów automatycznych
    20261115-213132/
      jellyfin.db         # kopia wgranej bazy (nazwa jak oryginału)
  backups/                # ręczne kopie (poza historią i limitem)
```

Ustawienia (`jf_port`, `jf_service`, `history_max`, `data_dir`, `db_path`, `disk_map`) trafiają domyślnie do **`jf_browser.settings.json` obok programu** (tryb portable) — nowa wersja w innym folderze nie ma configu, więc przechodzi **ponowną konfigurację** i tworzy dane u siebie. Gdy katalog programu jest niezapisywalny, fallback: `~/.config/jf_browser/settings.json` (albo `$XDG_CONFIG_HOME`; pod sudo katalog `SUDO_USER`). Katalog danych jest widoczny w Ustawieniach.

**Wymóg dla pakowania (AppImage/EXE/inne):** zachowanie musi być identyczne — config obok programu, pierwsze uruchomienie nowej wersji = setup, dane tworzone w wybranej lokalizacji. Docelowo (do zrobienia później) **instalator**: wykrywa ścieżkę instalacji, nadpisuje pliki programu, **importuje setup** z poprzedniej wersji (`data_dir`, `db_path`, `jf_port`, `jf_service`, `history_max`, `disk_map`) i uwzględnia zmiany.

### Zmiana folderu danych

Ustawienia → **Zmień folder danych…** przenosi `history/` i `backups/` programu do nowej lokalizacji i odtwarza tam `tmp/` po ponownym wczytaniu bazy. Folder docelowy musi być zapisywalny, nie może być głównym katalogiem dysku ani katalogiem domowym i nie może leżeć wewnątrz obecnego folderu danych (ani go zawierać). Historia i backupy są przenoszone z postępem; docelowe `history/` i `backups/` muszą być puste. Jeśli baza jest wczytana ze ścieżki, po przeniesieniu jest ponownie wczytywana z oryginału, a niezapisane zmiany kopii roboczej są odrzucane. Bazę wczytaną z pliku (tryb upload) trzeba najpierw wyeksportować albo wczytać ze ścieżki. Plik `jellyfin.db` i pliki mediów nie są przenoszone.

## 4. Model pracy i bezpieczeństwa

1. Przeglądanie i usuwanie dotyczy wyłącznie `work.db`.
2. **Odśwież z oryginału** odrzuca zmiany i pobiera świeżą bazę.
3. **Upload** podmienia oryginał kopią roboczą i zapisuje wpis historii.
4. **Revert** przywraca bazę z wybranego wpisu historii (te same zabezpieczenia co Upload).
5. Sygnatura oryginału (rozmiar + czas pliku i `-wal`) wykrywa zmianę po skopiowaniu → rebase usunięć po GUID.

Zabezpieczenia:

- domyślnie serwer słucha na `127.0.0.1`. Dostęp przez LAN wymaga zgodności adresu i portu w nagłówku Host z adresem połączenia,
- losowy token (16 bajtów hex) wstawiany do strony; POST wymaga `X-Token`, a eksport idzie przez formularz POST z polem `t`,
- **GET-y API i `/img` wymagają sesji**: ciasteczko `jfb_token` ustawiane przez `/` (HttpOnly, SameSite=Strict), lub nagłówek `X-Token`; cross-site `<img>` nie ma dostępu,
- strona jest wysyłana z `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `Referrer-Policy: no-referrer` i `Cache-Control: no-store`,
- w trybie sieciowym logowanie chroni stronę i API, a ciasteczko sesyjne ma atrybut Secure,
- **blokada usuwania z niedostępnego dysku** (patrz sekcja 8),
- przed Upload sprawdzenie, czy Jellyfin nie działa,
- `PRAGMA quick_check` nowej bazy przed podmianą,
- eksport i kopie historii zawierają całą bazę (konta, hashe haseł) — ostrzeżenie w UI.

## 5. Architektura

- `jf_browser.py` — logika bazy, dysków, historii, SQL i serwer HTTP; interfejs wczytywany z `ui/index.html`.
- `i18n.py` — słownik `TEXT` (8 języków), `tr()`, `set_lang()`, tłumaczenie powodów/statusów.
- `ui/index.html` — cały HTML/CSS/JS; `page_html()` wstrzykuje token i słownik tłumaczeń.

Stan: `con` (połączenie z `work.db`), `src`, `orig`, `work`, `tmp`, `dirty`, `deleted`, `sig`, cache `problems/pmap/libs/roots`, `kind` (`path`/`upload`), `unreadable`, `loading`, `setup`, `sqljob`.
Dostęp do bazy chroni `LOCK`; połączenie w `isolation_level=None`.
Baza ładuje się **w tle po starcie serwera**; `/api/info` zwraca `loading: true/false`, UI pokazuje „Wczytywanie bazy…" i sam przechodzi dalej.
Biblioteki i filtry korzystają z CTE/`IN` — nie ma tabel tymczasowych `_libfolders`/`_roots`.
Brak wczytanej bazy → `409 {nodb:true}` (poza trasami `/`, `/api/info`, `/api/priv`, `/api/jellyfin`, `/api/service`, `/api/open`, `/api/load`, `/api/reload`, `/api/pick`, `/api/history`, `/api/settings`, `/api/setup`, `/api/pickdir`, `/api/import-sql`, `/api/sqljob`, `/api/job`, `/api/backups`, `/api/pickpath`, `/api/openfolder`).

## 6. Wykrywanie bibliotek, dysków i problemów

Biblioteka = wiersz `BaseItems` o typie kończącym się na `.CollectionFolder`. Powiązanie z folderami fizycznymi pochodzi z pola `Data` (`PhysicalFolderIds`, `PhysicalLocationsList`, `CollectionType`). Foldery fizyczne: `TopParentId = Id` i rzeczywista ścieżka. Wynik w tabelach `_libfolders` i `_roots` (`Kind` = `lib`/`orph`).

### Statusy i kolory

| Status | Kolor | Znaczenie |
|---|---|---|
| `ok` | 🟢 | folder istnieje i nie jest pusty |
| `unmounted_fstab` | 🟠 | w fstab, brak w `/proc/mounts` (najpewniejszy sygnał odmontowania) |
| `empty` | 🟠 | pusty folder bez własnego montowania |
| `missing_mounted` | 🟠 | dysk zamontowany, folderu nie ma |
| `empty_mounted` | 🟠 | dysk zamontowany, folder pusty |
| `missing` | 🔴 | folderu nie ma i brak wpisu fstab |
| `unmounted` | 🟠 | urządzenie jest w systemie (lsblk), ale nie jest zamontowane |
| `detached` | 🔴 | urządzenie zniknęło z systemu (dysk odłączony) |
| `unknown` | ⚪ | nie sprawdzono (baza z innej maszyny / brak uprawnień) |
| — (0 wpisów) | 🔵 | dysk bez powiązań z bazą („poza bazą") |

`/etc/fstab`: wpisy `noauto` są pomijane; obsługiwane `\040` itd. Montowania: `/proc/mounts`, fallback `/proc/self/mounts`.

### Grupowanie po dyskach

- W **Ustawieniach** widoczne są foldery bibliotek (np. `/mnt/SG1/Films`, `/mnt/SG1/Series`) z licznikami wpisów i klikalnym filtrem.
- W **Połączeniu** dyski są grupowane po **punkcie montowania** (`/proc/mounts`, najdłuższe dopasowanie): np. `/mnt/SG1` zamiast podfolderów. Bez mountów fallback: pierwsze dwa segmenty ścieżki, litera dysku (`D:\`), `/Volumes/Nazwa`.
- Kolor dysku w Połączeniu = najgorszy status wśród folderów; kliknięcie/filtrowanie tylko w Ustawieniach (Połączenie to czysta informacja).
- **Mapowanie ścieżka → urządzenie (`lsblk`):** przy pierwszym zamontowaniu program zapamiętuje w ustawieniach (`disk_map`), które urządzenie (`sdb1`, `sdc1`…) odpowiada danemu punktowi montowania. Dzięki temu po odmontowaniu rozpoznaje:
  - `unmounted` (🟠) — urządzenie jest w systemie, ale nie jest zamontowane,
  - `detached` (🔴) — urządzenie zniknęło z systemu (dysk fizycznie odłączony).
  Bez `lsblk` używany jest fstab (`unmounted_fstab`).
- Ustawienia i Połączenie odświeżają statusy przy otwarciu oraz co 15 s, dopóki są otwarte.

### Docker

W kontenerze (właściwe miejsce uruchomienia) bind mounty i wolumeny widać w `/proc/mounts` pod ścieżkami docelowymi (`/data`, `/mnt/SSD`) — grupowanie działa; nazwa wolumenu (`ssd-data`) nie ma znaczenia. Na hoście wolumen nazwany nie jest montowaniem (to katalog w `/var/lib/docker/volumes/...`), a bind mount widać pod ścieżką źródłową. Gdy baza pochodzi z kontenera, a program działa na hoście, ścieżki kontenera zwykle nie istnieją → statusy `unknown` (szare). Uruchamiać program w kontenerze (`docker exec`) dla pełnej zgodności.

### Problemy

| Powód | Reguła |
|---|---|
| brak pliku/folderu na dysku | ścieżka istnieje w bazie, nie ma jej na dysku, a root jest `ok`/`unknown` |
| dysk/folder główny niedostępny: *status* | jak wyżej, ale root ma status inny niż `ok`/`unknown` |
| poza bibliotekami (osierocony wpis) | wiersz pod folderem odpiętym od biblioteki |
| duplikat ścieżki | ta sama para (`Path`, `Type`) więcej niż raz |
| zdublowana pozycja w bibliotece | ta sama (typ, nazwa bez wielkości liter, rok) na najwyższym poziomie biblioteki |
| zdublowany odcinek | ta sama trójka (`SeriesId`, `ParentIndexNumber`, `IndexNumber`) |

Trzystanowe istnienie pliku: `True` / `False` / `None` (brak uprawnień). `None` nie jest traktowane jako brak pliku — wiersz ma `?` i ostrzeżenie o niepełnych wynikach.

## 7. Interfejs

**Menu górne:** `Jellyfin DB Editor` · Ustawienia · Połączenie · Historia · SQL · Języki ▾ (przełączanie na żywo, zapamiętywane w `localStorage`; przy pierwszym uruchomieniu język z przeglądarki) · 🛠 **Setup** — ponowne otwarcie konfiguracji (folder danych + baza `jellyfin.db`), z możliwością anulowania; przydatne, gdy ścieżki zostały źle ustawione. W prawym górnym rogu stale widoczne są oznaczenie języka i wersja programu; mała plakietka **USER / SUDO / ADMIN / ROOT** pokazuje aktywny tryb uprawnień i pojawia się na lewo od nich, nie przesuwając języka ani wersji. Na Windows `ADMIN` tylko przy procesie uruchomionym z podniesionymi uprawnieniami (UAC), na Linuksie `SUDO` po aktywacji trybu ADMIN, na macOS `ADMIN` dla członka grupy admin lub `SUDO` przy aktywnej sesji; przy nieznanej platformie plakietka jest ukryta.

**Lewy panel:** kategoria (biblioteki lub typy + kategorie ostrzegawcze), sortowanie, „Wszystkie problemy", wyszukiwanie, chip filtra dysku (`Disk: … ✕`), lista pozycji (miniatura, nazwa, ścieżka, powody), przycisk **Pokaż więcej** (gdy wyników jest więcej niż pobrane 2000; kolejne porcje po 2000, bez górnego limitu — do końca wyników), na dole przycisk **Upload** (ikona ⬆ + pogrubione „Upload" + mniejszy opis).

**Prawy panel:** tytuł, „Zaznacz problemy" + checkbox **„wszystkie dyski"**, „Zaznacz wszystko", „Wyczyść", **Delete selected (N)**, „lub", **SQL script manual (N)** (oba czerwone), tabela drzewa.

**Ustawienia:** status bazy (przy braku bazy **czerwony** komunikat „Baza nie wczytana" z powodem), folder danych + **Zmień folder danych…**, odświeżenie, kopia zapasowa, wczytywanie ścieżki/pliku (także systemowe okno wyboru; bez sudo, anulowanie nie blokuje UI), eksport, sekcja **Sieroty w tabelach powiązanych** (sprawdzenie + podgląd próbek + czyszczenie z pominięciem `UserData`), sekcja **Dyski** (liczniki + filtr + „Sprawdź ponownie"; bez bazy pokazuje komunikat i wyłącza odświeżanie), sekcja historii (limit + ostrzeżenie o miejscu + czyszczenie).

**Edycja wpisów:** dwuklik na wierszu listy lub dowolnym rekordzie w widoku serialu/drzewa otwiera edytor. Pola podstawowe: `Name`, `SortName`, `ProductionYear`, `IndexNumber`, `ParentIndexNumber`, `SeriesName`. Checkbox **Zaawansowane** odsłania `Path`, `Data` JSON, `ParentId`, `TopParentId`, `SeriesId`, `SeasonId`, `PrimaryVersionId` oraz `ForcedSortName`/`OriginalTitle`, jeśli te kolumny istnieją. `Data` musi być obiektem JSON; referencje hierarchii muszą istnieć, a `ParentId` nie może utworzyć cyklu. `Id` i `Type` pozostają tylko do odczytu. Wartości są walidowane i zapisywane w transakcji w kopii roboczej; każdy zmieniony wpis liczy się raz, a historia Uploadów zapisuje edycje osobno od usunięć. Zmiany zaawansowane mogą uszkodzić Jellyfin i mogą zostać nadpisane przy odświeżeniu metadanych — zrób kopię zapasową. Jeśli oryginał zmieni się przed Uploadem, program nie przemapuje edycji po cichu — trzeba wczytać bazę ponownie i powtórzyć edycję.

**Połączenie:** status Jellyfina (zielony przy działającym), „Sprawdź ponownie", port, lista dysków (bez klikania/liczników), start/stop usługi, opcja **„Automatycznie zatrzymuj i uruchamiaj Jellyfin (bez potwierdzeń)”** i tryb ADMIN. Opcja pomija pytania stop/start przy Uploadzie, Przywracaniu, backupie oryginału i ręcznym przycisku **Stop**; sam stop nadal jest wykonywany. Przy każdym starcie Jellyfina — także z okna Połączenie — w pasku pojawia się na chwilę subtelny komunikat „Jellyfin za chwilę wystartuje…" (między tytułem a „Zaznacz problemy"), znikający po wykryciu działania. Na Windows przyciski start/stop sterują wykrytą usługą Jellyfina i w razie potrzeby pokazują UAC. Upload, Przywracanie i backup oryginału mogą zatrzymać usługę, zrobić kopię, podmienić bazę i uruchomić usługę ponownie w jednej operacji UAC.

**Historia:** dwie sekcje:
- **automatyczne** — wpisy z Uploadów (wersja, data, `−N +M`, `⚠ brak pliku`), rozwijane szczegóły, **Restore**;
- **Ręczne kopie** (na dole, przycisk **Backup**) — pełne kopie w `<data_dir>/backups/`, poza limitem historii; wpis pokazuje wersję, datę i rozmiar, a po rozwinięciu **różnice względem aktualnie wczytanej bazy**: `+N` (w kopii, brak w bazie) na zielono i `−N` (w bazie, brak w kopii) na czerwono — z listą pozycji. Backup pokazuje **postęp procentowy**. Każdy wpis ma **Przywróć** (podmiana oryginału tą kopią, z tymi samymi zabezpieczeniami co Upload: usługa, uprawnienia, schemat, `quick_check`) oraz **kosz** (usunięcie pojedynczej kopii z potwierdzeniem). Backup kopiuje **żywy oryginał** bazy (wraz z `-wal`/`-shm`); w trybie upload, gdzie nie ma ścieżki oryginału, kopiuje kopię roboczą. Przed backupem oryginału Jellyfin **musi być zatrzymany** — program robi to sam i po zakończeniu proponuje ponowne uruchomienie (albo robi to automatycznie, gdy włączona jest powyższa opcja).

Osobny przycisk **Backup kopii roboczej** w prawym panelu zapisuje aktualną kopię roboczą (z edycjami i usunięciami) w `<data_dir>/backups/working-copy/`. Jest wyszarzony, gdy nie ma zmian. Kopie robocze są teraz dopisywane do listy **Ręczne kopie** (oznaczone **Kopia robocza**) i można je przywracać lub usuwać tak jak pozostałe backupy. Okno Historii pokazuje oba foldery i przyciski **Otwórz folder backupów** / **Otwórz folder kopii roboczych**, więc lokalizacja jest widoczna na stałe, a nie tylko w krótkim komunikacie. „Wyczyść historię" w Ustawieniach usuwa **tylko automatyczną historię** — ręczne kopie zostają.

**SQL:** osobne okno z importem dumpu (`.sql` / `.sql.gz`, strumieniowo, z paskiem postępu: przesyłanie → rozpakowanie → wykonywanie poleceń) oraz eksportem `.sql` i `.sql.gz`. Po imporcie baza jest traktowana jak plik z komputera (`kind=upload`) — Upload wyłączony, dostępny eksport SQL/.db.

**SQL (skrypt ręczny):** osobne okno z gotowym skryptem `sqlite3`, przyciskami Copy i **Download .sql**.

**Porównaj:** okno między SQL i Językami porównuje obecną bazę z `.bak` lub innym `.db`. Pokazuje `+` wpisy tylko w B, `−` tylko w A i `~` zmienione; po kliknięciu wiersza widać starą/nową wartość każdego pola oraz diff JSON dla `Data`. Baner sprawdza, czy pliki pochodzą z tej samej instancji Jellyfina, używając `data/device.txt` i wspólnych GUIDów elementów/użytkowników. **Pokaż pola techniczne** włącza `DateLastSaved`/`DateLastRefreshed` i od razu powtarza porównanie.

**Ładowanie:** cienki pasek u góry przy każdym zapytaniu, spinner w długich przyciskach, ekran „Wczytywanie bazy…" z **procentem** (pod wyszukiwarką) przy starcie i po zapisie setupu, oraz procentowy postęp przy „Odśwież z oryginału" (fazy: kopiowanie, przygotowanie kopii roboczej).

**Ekran „Nie wczytano bazy":** przyciski ADMIN / ścieżka / plik z komputera / okno systemowe oraz **stała lista języków pod oknem** (PL/EN/DE/FR/ES/RU/IT/NL); przełącza cały interfejs i powód błędu (tłumaczony po stronie serwera wg `X-Lang`). Ikona **⏭** pomija ekran (menu i ustawienia zostają dostępne); przy ponownym odświeżeniu bez bazy ekran nie wraca do przeładowania strony.

**Wybór pliku z komputera:** w Chrome/Edge używane jest `showOpenFilePicker` (bez fokusu na ukrytym inpucie), w pozostałych przeglądarkach klasyczne pole pliku poza ekranem z czyszczeniem i zdjęciem fokusu po anulowaniu.

**Sortowanie** listy jest alfabetyczne po tytule (`Name`), z tie-breakiem po roku i Id — nie po ścieżce. Dla grup duplikatów wpisy bez istniejących plików dostają podpowiedź **„💡 sugerowane usunięcie"** (o ile w grupie jest choć jeden istniejący plik).

Limity: lista jest stronicowana po 2 000 (`Pokaż więcej` do końca wyników, API `limit` maks. 5 000); problemy do 5 000 — gdy jest ich więcej, tytuł pokazuje „Problemy: 5000 z N wpisów (limit)".

### Aktualizacje aplikacji desktopowej

W **Ustawienia → Aktualizacje** można wyłączyć domyślne sprawdzanie co 24 godziny lub użyć przycisku **Sprawdź teraz**. Kontrola działa w tle przy otwartym edytorze lub po kolejnym uruchomieniu. Wynik i preferencje są zapisywane obok ustawień programu. Edytor odpytuje wyłącznie [publiczne stabilne wydania](https://github.com/falezor/Jellyfin-Database-editor/releases/latest). Do GitHuba nie wysyła bazy ani jej ścieżek.

Kliknij numer nowszej wersji na górnym pasku, aby zobaczyć opis zmian. Pobieranie wymaga zwykłego konta i kliknięcia **Pobierz aktualizację**. Edytor sprawdza rozmiar i sumę SHA-256 z metadanych GitHuba. Plik zostaje w osobnym podfolderze `~/Downloads`.

Najpierw zakończ operacje i zapisz lub odrzuć oczekujące zmiany. W zainstalowanej wersji Windows wybierz **Zaktualizuj i uruchom ponownie** i zaakceptuj UAC. Po zamknięciu edytora program pomocniczy sprawdza ponownie sumę pełnego instalatora, uruchamia go bez kreatora, weryfikuje zainstalowaną wersję i otwiera edytor jako zwykły użytkownik. Po anulowaniu UAC uruchom edytor ręcznie. Na macOS i Debianie można zlecić otwarcie instalatora przy zamknięciu okna. W przypadku portable, ZIP ze źródłami i AppImage po zamknięciu edytora podmień program ręcznie, zachowując dane i ustawienia.

## 8. Usuwanie

- `DELETE FROM BaseItems WHERE Id IN (…)` w jednej transakcji na kopii roboczej (paczki po 500, max 50 000).
- **Ochrona dysków:** dla wybranych wpisów ustalany jest root (`TopParentId`):
  - root `missing` (🔴) → serwer **odmawia** (`e_disk_blocked`), chyba że przyjdzie `force: true`,
  - root pomarańczowy → przechodzi, ale UI ostrzega.
- **Prompt „usuń mimo to"** pojawia się tylko w dwóch miejscach: przy **Delete selected** i przed wygenerowaniem **SQL script manual** (anulowanie = brak operacji).
- **„Zaznacz problemy"** domyślnie pomija wpisy z czerwonych dysków; checkbox „wszystkie dyski" zaznacza bez wyjątku.
- Usuwane są tylko wiersze `BaseItems` (bez kaskady; tak jak ręczne `sqlite3`). Usunięcie serii nie usuwa sezonów/odcinków — użyć „Zaznacz wszystko" w jej drzewie. Sieroty w tabelach powiązanych można wyczyścić osobno w Ustawieniach (sekcja **Sieroty w tabelach powiązanych**, `UserData` jest pomijane; kolumny są pokazywane jako `tabela.kolumna`, a każdy wiersz tabeli liczy się raz). Puste wartości i pusty GUID nie są traktowane jako sieroty, a przed czyszczeniem pokazywane są przykładowe wiersze.
- „SQL script manual" generuje `systemctl stop/start` albo `docker stop/start` (zależnie od wykrytej usługi), `sqlite3 … DELETE … IN (…)`, `SELECT changes(); COMMIT;`; na Windows używa `sc.exe stop/start`, gdy wykryta jest usługa Jellyfina, a w przeciwnym razie wstawia komentarze.

## 9. Upload

Front: sprawdzenie Jellyfina (propozycja zatrzymania), monit o sudo, potwierdzenie, potem pytanie o start Jellyfina.

Serwer: odmowa dla bazy „z komputera" i bez zmian; blokada przy działającym Jellyfinie (systemd lub port; `--no-service-check` pomija); wymóg zapisu; **rebase** przy zmienionej sygnaturze; **pierwszy Upload w sesji** tworzy anchor i opcjonalny `.bak` `<baza>-RRRR-MM-DD_GG-MM-SS.bak` z **żywego pliku** (kopia + `-wal`/`-shm`, ponowna kontrola sygnatury przed podmianą; kolejne Uploady nie tworzą nowych `.bak`); `quick_check`; **walidacja schematu** (porównanie tabel nowej bazy z oryginałem — brakujące tabele = blokada z `force_schema`); atomowa podmiana z zachowaniem właściciela/uprawnień; usunięcie starych `-wal`/`-shm`; **wpis do historii** (diff `orig` vs working copy) i ponowne wczytanie kopii roboczej.

## 10. Historia

- Każdy Upload zapisuje pełną kopię wgranej bazy w `<data_dir>/history/<id>/<nazwa bazy>` oraz wpis w `index.json` (id, data, wersja Jellyfina z UI, liczniki i listy `−`/`+`, rozmiar). `tmp/` służy wyłącznie do plików sesji i jest czyszczone przy zamknięciu.
- Wersja Jellyfina jest aktualizowana przy **każdym udanym wykryciu**; najnowsza wartość jest używana dla nowych wpisów, gdy serwer jest zatrzymany. Jeśli nigdy jej nie wykryto, wpis pokazuje „wersja nieznana” (wersji nie ma w pliku bazy).
- **Pierwszy Upload w sesji** tworzy chroniony **główny backup sesji (anchor)**. Jest pomijany przez limity i „Wyczyść historię” do końca procesu; po restarcie staje się zwykłym wpisem do usunięcia.
- Limit: `history_max` 1–50 (domyślnie 5). Opcjonalny limit rozmiaru (`history_max_size_mb`, 0 = off) usuwa najstarsze zwykłe wpisy; anchor sesji nie liczy się do limitu.
- **Revert** przywraca wybrany wpis jak Upload: te same testy (Jellyfin zatrzymany, uprawnienia, opcjonalny backup), walidacja schematu, `quick_check`, atomowa podmiana, przeładowanie kopii roboczej. Revert nie tworzy nowego wpisu historii.
- Brak pliku kopii: oznaczany przy dacie (`⚠ brak pliku`), Restore zablokowany; przy starcie lista braków trafia do konsoli.
- Czyszczenie całej historii z potwierdzeniem (nieodwracalne, z wyjątkiem anchora sesji). Historia przeżywa restart programu; sesyjne `tmp/jfdb_*` są usuwane przy wyjściu, a pozostałe po awarii i starsze niż 24 h — automatycznie przy starcie.
- **Pliki `.bak`:** pierwszy Upload z backupem w sesji tworzy jeden `.bak`, kolejne już nie. Opcjonalny `bak_keep` zostawia N najnowszych plików programu `<baza>-*.bak`; domyślnie **10**, 0 = off, maks. 10. Bieżący `.bak` sesji jest chroniony, a ręczne kopie w `backups/` nie są ruszane.

## 11. Wczytywanie i eksport

- **Z innej ścieżki** — `POST /api/open` (Upload możliwy).
- **Z komputera** — `POST /api/load` (surowe bajty, nagłówek `X-Filename`), sprawdzany nagłówek SQLite i tabela `BaseItems`; rodzaj `upload` (tylko eksport).
- **Import SQL** przez `POST /api/import-sql` przyjmuje surowe bajty i nazwę w `X-Filename`. Biblioteka SQLite Pythona przetwarza strumieniowo pliki `.sql` i `.sql.gz`. Import odrzuca polecenia powłoki, dołączanie zewnętrznych baz, tworzenie tabel wirtualnych i niedozwolone ustawienia PRAGMA. Baza trafia do kopii roboczej (`kind=upload`). Postęp udostępnia `/api/sqljob`.
- **Eksport SQL** — formularz POST `/api/export-sql` z polem `t=<token>` (i `gz=1` dla `.sql.gz`): pełny dump `iterdump()` z kopii roboczej; token nie trafia do URL/historii przeglądarki.
- **Eksport** — formularz POST `/api/export` z polem `t=<token>` → `jellyfin-kopia-robocza_<data>.db`. Token w URL nie jest już obsługiwany.

## 12. Tryby LIMITED / ADMIN

| Tryb | Opis |
|---|---|
| LIMITED | domyślny; operacje administracyjne przez jednorazowy pomocnik UAC (Windows) albo po aktywacji sudo (Linux) |
| ADMIN (sudo) | hasło sudo; sesja wygasa po 15 min bezczynności |
| ADMIN (root) | program uruchomiony jako root |

Hasło idzie tylko na stdin `sudo`, nie jest zapisywane. Dalej działa linuxowy proces pomocniczy ze stałym zestawem operacji: `ping`, `stat`, `read`, `install`, `remove`, `svc` (systemd/Docker, nazwa walidowana). Wymaga systemowego `python3` (do zmiany przy pakowaniu AppImage). Windows ma osobny, jednorazowy pomocnik UAC (`win_elevation.py`).

Na **Windows** tryb ADMIN (sudo) nie istnieje: `GET /api/priv` zwraca `platform:"windows"` i `mode:"limited"`, a `POST /api/priv {action:"enable"}` → `400`. Operacje administracyjne wykonuje jednorazowy pomocnik UAC (`win_elevation.py`), a nie stała sesja sudo. Przycisk w UI jest wyłączony, a na ekranie „Nie wczytano bazy" ukryty. Plakietka w pasku pokazuje `USER` albo `ADMIN` na podstawie `IsUserAnAdmin()` (proces z podniesionymi uprawnieniami).

## 13. API HTTP (lokalne)

GET-y `/api/*` i `/img` wymagają ciasteczka sesji ustawianego przez `/` (HttpOnly, SameSite=Strict), lub nagłówka `X-Token`. POST-y wymagają `X-Token` (poza formularzami eksportu).

| Trasa | Metoda | Token | Opis |
|---|---|---|---|
| `/` | GET | – | interfejs (token wstawiany do strony) |
| `/api/info` | GET | – | ścieżka, dirty, kind, label, nodb, nodb_reason, platform, loading, setup |
| `/api/setup` | GET / POST | POST | stan konfiguracji (`platform`, `db_default`, `db_options`); zapis `path` (folder danych) |
| `/api/pickdir` | POST | tak | systemowe okno wyboru folderu |
| `/api/types` | GET | – | kategorie: biblioteki albo typy |
| `/api/list` | GET | – | `type`, `sort`, `q`, `disk` (filtr dysku), `limit` (strona, domyślnie 2000, maks. 5000), `offset` (paginacja bez górnego limitu) |
| `/api/tree` | GET | – | drzewo pozycji (`id`) |
| `/api/problems` | GET | – | problemy `{items, total, limit}` |
| `/api/disks` | GET | – | dyski (`refresh=1` przelicza statusy): `disks` (foldery) i `mounts` (punkty montowania) |
| `/img` | GET | – | obraz po `id` |
| `/api/export` | POST | pole `t` lub `X-Token` | kopia robocza; POST z formularza nie ujawnia tokenu w URL/historii |
| `/api/jellyfin` | GET / POST | POST | stan; akcje `test`, `save`, `scan` |
| `/api/priv` | GET / POST | POST | tryb + `platform` + `label` (`user`/`sudo`/`admin`/`root`); `enable` (hasło), `disable`; Windows: `enable` → 400 |
| `/api/service` | GET / POST | POST | usługa; `start`, `stop` |
| `/api/history` | GET / POST | POST | lista (`id` = szczegóły); POST `{action:"clear"}` |
| `/api/backup` | POST | tak | kopia żywego oryginału w `<data_dir>/backups/` + wpis metadanych (`ver`, `source`); `working:true` zapisuje kopię roboczą i również dopisuje wpis do indeksu |
| `/api/backups` | GET / POST | POST | lista ręcznych kopii (także kopii roboczych z `folder:"working-copy"`), `dir`/`working_dir`; `id` = różnice względem bieżącej bazy; POST `{action:"delete", id}` lub `{action:"revert", id, backup, force_schema}` |
| `/api/openfolder` | POST | nie | otwiera folder backupów w menedżerze plików; `{working:true}` otwiera folder kopii roboczych |
| `/api/job` | GET | – | postęp operacji (np. reload: fazy i bajty) |
| `/api/sqljob` | GET | – | postęp importu SQL (faza, bajty) |
| `/api/import-sql` | POST | tak | surowy dump SQL / `.sql.gz` (`X-Filename`) |
| `/api/export-sql` | POST | pole `t` lub `X-Token` | dump SQL (`gz=1` → `.sql.gz`); POST jak wyżej |
| `/api/orphans` | GET / POST | POST | sieroty w tabelach powiązanych; GET zwraca próbki, POST `{clean:true}` usuwa i zwraca `removed`/`total` |
| `/api/settings` | POST | tak | `history_max`, `data_dir` |
| `/api/delete` | POST | tak | `ids`, `force` |
| `/api/upload` | POST | tak | `backup`, `ver` → wpis historii |
| `/api/revert` | POST | tak | `id`, `backup` |
| `/api/reload` | POST | tak | odrzuć zmiany |
| `/api/open` | POST | tak | `path` |
| `/api/load` | POST | tak | surowy plik bazy |
| `/api/pick` | POST | tak | systemowe okno wyboru bazy i od razu otwarcie (starsza ścieżka) |
| `/api/pickpath` | POST | tak | systemowe okno wyboru bazy — zwraca `path` bez otwierania (bez sudo) |

Błędy: JSON `{error}`; `403 need_admin`, `409 {nodb, loading}`.

## 14. Zakres danych Jellyfina

`BaseItems`: `Id`, `Name`, `SortName`, `Type`, `Path`, `ParentId`, `TopParentId`, `SeriesId`, `SeasonId`, `SeriesName`, `IndexNumber`, `ParentIndexNumber`, `ProductionYear`, `Size`, `PrimaryVersionId`, `Data`.
`BaseItemImageInfos`: `Id`, `ItemId`, `ImageType` (0–12), `Path`.
Typy: `…CollectionFolder`, `…Series`, `…Season`, `…Episode`, `…Movie` i inne.

Schemat z epoki EF Core (Jellyfin 10.10+). Wersji Jellyfina nie da się ustalić z pliku bazy — pokazuje ją tylko `/System/Info/Public` działającego serwera.

## 15. Tłumaczenia

Języki: **pl, en, de, fr, es, ru, it, nl** (ok. 230 kluczy). Jedno źródło prawdy w Pythonie (`TEXT`): UI wstawia słownik do strony, serwer tłumaczy komunikaty błędów i powody problemów na podstawie nagłówka `X-Lang`. Powody i statusy dysków są przechowywane jako klucze, tłumaczone przy wysyłce.

## 16. Testy

Wykonane na kopii bazy użytkownika (2 tabele) oraz w przeglądarce (Chromium w aplikacji):

- import, biblioteki, duplikaty, drzewo, wyszukiwanie, eksport,
- usuwanie → reload (oryginał nietknięty), upload z backupem i historią, revert (16625 → 16615 wpisów),
- historia: wpisy, rozwijanie, przycinanie po limicie, czyszczenie, brak pliku → blokada Restore,
- instalator: odrzucenie root/home, utworzenie nowego folderu, trwałość po restarcie,
- dyski: punkty montowania (Linux/Windows/macOS/Docker), fstab z `noauto`, `\040`, NFS, statusy i kolory; `lsblk` z mapą ścieżka→urządzenie: zamontowany, obecny-niezamontowany (`unmounted`), odłączony (`detached`), fallback fstab, brak `lsblk` → `unknown` na Windows,
- **config portable 1.6.13:** nowy folder wersji → brak configu → setup; po zapisie `jf_browser.settings.json` obok programu i backup w nowym folderze (stary `backups/` bez zmian).
- **wykrywanie bazy 1.6.19:** lista domyślnych ścieżek (Windows/Linux/Docker/folder programu), wybór `jellyfin.db` w setupie i zapis `db_path`; test: setup z wybraną bazą → wczytana, restart **bez `--db`** wczytuje ją z configu; `valid_db_file` odrzuca `.sql` i brak pliku.
- **szybkie poprawki 1.6.18:** `None` w nazwie `.bak` = zajęte; `PRIV_LOCK` jako RLock (priv_disable pod lockiem, bez blokady); `install_file` tylko z zapisywalnym katalogiem (+ fallback); `reset_work` odporny na błąd i odtwarza połączenie; timeout 30 s przy `/api/load` i imporcie SQL (400 zamiast wiszenia); GET bez ujawniania wyjątków (ogólny komunikat + log); `/api/problems` zwraca `{items,total,limit}` i UI pokazuje „z N wpisów (limit)".
- blokada usunięcia z `missing` bez `force`, z `force` przechodzi; pomarańczowy bez blokady,
- UI: menu, okna, filtry, paski ładowania, przełączanie języków,
- **refaktor 1.4.0:** interfejs w `ui/index.html`, tłumaczenia w `i18n.py`; sprawdzone: strona z tokenem i słownikiem, brak placeholderów, tłumaczenia API (de), eksport SQL, historia, dyski, brak błędów w konsoli.
- **walidacja schematu:** porównanie tabel nowej bazy z oryginałem — ta sama struktura przechodzi bez ostrzeżeń, brakujące tabele (np. przy okrojonej kopii) dają `409 {schema:true}` i `force_schema` przechodzi.
- **Host 1.5.2:** brak nagłówka → 403, domena (rebinding) → 403, `127.0.0.1`/`localhost`/IP LAN/`[::1]` → 200; POST z domeną → 403.
- **1.6.0:** backup z historii (plik w `backups/`), postęp `%` przy reload, sortowanie po tytule, podpowiedź „sugerowane usunięcie", czytelne błędy importu SQL (`.db`/binarne), ukrywanie okien systemowych bez tkinter/DISPLAY, popup wyjaśniający brak kluczowych tabel, status dysków oparty na montowaniach (Linux) także przy braku dostępu do żadnego folderu.
- **1.6.6:** ręczne kopie jako osobna sekcja historii z metadanymi i różnicami względem bieżącej bazy (`+` w kopii / `−` w bazie); test: po usunięciu wpisu różnica `+1`, po reloadzie `—`.
- **1.6.9:** „Wyczyść historię" usuwa tylko automatyczną (test: 5 wpisów usuniętych, 2 ręczne kopie zostały); kosz przy każdej ręcznej kopii usuwa plik i wpis (test: potwierdzenie → ubyła 1 kopia, plik zniknął).
- **Windows 1.6.24:** `/api/priv` → `platform:windows`, `mode:limited`, `sudo:false`; `POST enable` → 400 z komunikatem o braku sudo; przycisk ADMIN wyłączony, ukryty na ekranie braku bazy; okno ścieżki: otwarcie, Enter, Esc i Anuluj; `cancel` pola pliku czyści wartość i zdejmuje fokus; brak błędów konsoli (poza celowym 400 z testu złej ścieżki).
- **1.6.25:** `/api/setup` → `platform:windows`, `db_default:C:\ProgramData\...`; okno „innej ścieżki" domyślnie pokazuje ścieżkę Windows (mimo bieżącego `src` w stylu linuksowym); ścieżka linuksowa na Windows → `400 e_path_style` (test API: EN/DE, komunikat PL sprawdzony w `tr`); wybór pliku w Chromium idzie przez `showOpenFilePicker` (test: wywołanie 1, anulowanie Esc, UI odpowiada natychmiast, fokus wraca na przycisk); ikona ⏭ ukrywa ekran braku bazy i nie wraca po `refreshStatus`; menu Ustawienia działa po pominięciu; brak błędów konsoli.
- **1.6.26:** bez bazy `#status` ma klasę `bad` (czerwony) i tekst „Baza nie wczytana. Nie znaleziono pliku: …”; sekcja Dyski w Ustawieniach i Połączeniu pokazuje komunikat o braku bazy, przycisk odświeżania jest wyłączony; brak żądań `/api/disks` (konsola bez 409). Po wczytaniu bazy: status zielony, dyski wypełnione, „Sprawdź ponownie" wysyła `/api/disks?refresh=1`.
- **1.6.27:** start z `--db /var/lib/...` na Windows → ścieżka pominięta, `/api/info` zwraca `platform:windows` i `src`/`nodb_reason` z `C:\ProgramData\...`; napis na ekranie braku bazy i czerwony status w Ustawieniach pokazują ścieżkę Windows; brak śladu ścieżki linuksowej w UI; brak błędów konsoli.
- **1.6.28:** `/api/priv` → `label:"user"` na Windows bez podniesionych uprawnień; plakietka `USER` obok języka (szara), tooltip tłumaczony; symulacja `ADMIN`/`ROOT`/`SUDO` daje odpowiednie kolory i podpisy; zmiana języka aktualizuje tooltip; brak błędów konsoli.
- **1.6.29:** backup przy Uploadzie z żywego pliku (kopia + `quick_check` na tymczasowym serwerze, 16 625 wpisów); brak tabel tymczasowych — biblioteki/filtry działają przez CTE/`IN`, testy typów/listy/problemów; cache `stat` (drugie sprawdzenie z pamięci, czyszczenie przy odświeżeniu); `limit` listy (5/50 wierszy) i „Pokaż więcej"; równoległy skan portów (20 portów × 0,2 s → 0,2 s); czyszczenie 35 sierot obrazów i powrót przez reload; usuwanie starych `jfdb_*` (24 h); skrypt SQL Docker/systemd; POST eksportu `.db`/`.sql.gz` (200, poprawne nazwy plików); docstring platform.
- **1.6.30:** prawdziwa paginacja `limit`/`offset` bez sufitu 20 000; test na kopii z **46 625** wpisami — `offset=20000` i `offset=30000` zwracają dalsze pozycje „Over20k"; UI dokłada 5 → 10 wierszy; sortowanie problemów nadal skanuje wszystkie pasujące pozycje (może być wolniejsze na ogromnych bibliotekach).

**Niesprawdzone:** prawdziwe `sudo`/`systemctl`/Docker w tej sesji, systemd automount, operacje administracyjne na macOS, wydajność na bardzo dużych bazach (>1 GB), miniatury z prawdziwych folderów w trybie ADMIN, realny skan portów na Linuksie (logika równoległa sprawdzona na makiecie). Sterowanie usługą i monity UAC sprawdzono w testowych wersjach Windows.

### Zmiany w 1.0.3

Prawy przycisk myszy i **Usuń** usuwają tytuł razem z jego pozycjami w drzewie z kopii roboczej. Foldery strukturalne, generowane widoki Jellyfina i rekord zastępczy UserData są ukryte w widokach edycji.

Okno Połączenie pamięta ostatni potwierdzony port i ponawia sprawdzanie co około pięć sekund, dopóki jest otwarte, a Jellyfin nie odpowiada. Port można zmienić przyciskiem **Port…**.

Edytor zapisuje wybrany motyw w ustawieniach. Domyślny jest Auto. Gdy brak WebView2 Runtime powoduje otwarcie przeglądarki przez launcher Windows, domyślny jest Dark.

## 17. Znane ograniczenia

- Sieroty w tabelach powiązanych nie są usuwane automatycznie razem z `BaseItems` — trzeba użyć osobnej sekcji w Ustawieniach (pomija `UserData`, ignoruje puste wartości/pusty GUID i pokazuje próbki przed czyszczeniem).
- Kontrola dysków działa tam, gdzie te same ścieżki istnieją (serwer/kontener); przy bazie z innej maszyny bez `/proc` statusy są „nie sprawdzono". Na Linuksie (są montowania) brak dostępu do folderów daje czerwony/pomarańczowy, a nie szary.
- Program i Jellyfin w różnych przestrzeniach montowania (host vs kontener) → ścieżki kontenera mogą wyjść jako „brak" (chroni blokada usuwania).
- macOS: brak `/proc` — nie wykryje odłączonego wolumenu, tylko brak folderu.
- Montowania systemd `automount` (bez fstab) nie są rozpoznawane jako oczekiwane.
- Import `.sql` i `.sql.gz` działa bez zewnętrznego programu `sqlite3`.
- W trybie LIMITED miniatury z chronionych folderów się nie wyświetlą.
- Zwykła lista jest stronicowana (`limit`/`offset`), ale sortowanie „najpierw problemy" i „tylko problemy" pobiera wszystkie pasujące wiersze do analizy — przy bardzo dużych bibliotekach (setki tysięcy) może to być wolne.

## 18. Paczki i testy

Przenośne EXE i instalatory NSIS są opisane w [dokumentacji Windows](windows/README.md). AppImage pozostaje eksperymentalny. Testy automatyczne znajdują się w katalogu `tests/`.

## 19. Wersjonowanie

Lokalne kompilacje mają czwarty numer, np. `1.0.4.23`. Zwiększaj go przy kolejnych
testach bez publikacji. W Windows każdy człon musi mieścić się w zakresie 0–65535.
Aktualizator sprawdza wyłącznie oficjalne wydania trzyczłonowe na GitHubie.
Wersja `1.0.4.23` pomija `1.0.4` i przyjmuje `1.0.5`. Przy wydaniu usuń czwarty
człon i zwiększ wersję publiczną. Tagi i changelog dotyczą wydań publicznych.

Schemat **X.Y.Z**: `X` — główna linia / duża zmiana, `Y` — dodanie funkcji, `Z` — poprawka lub bardzo mała zmiana (np. `0.7.1`). Publiczna linia main używa **1.0.x** od 1.0.0; wcześniejsze 0.x.x i historyczne wydania rozwojowe 1.x pozostają w `Wersje.md`. Każde oficjalne wydanie ma własny commit i **nowy tag** `vX.Y.Z` (tagi są niezmienne; commity nigdy nie są usuwane; dokumentacja bez osobnego tagu). Każde oficjalne wydanie ma też **release GitHub z ZIP-em**. ZIP release zawiera program, UI, README/licencję i changelogi; bez testowych baz, analizy i danych runtime. Paczkę buduje `python scripts/build_release.py vX.Y.Z`. Bieżące wydanie to `1.0.5`.

## Zabezpieczenia wersji 1.0.5

- Do pracy zdalnej zalecamy Cockpit albo tunel SSH. Bezpośredni LAN uruchamiaj w terminalu, np. `python3 jf_browser.py --host 192.168.1.20 --tls-cert cert.pem --tls-key key.pem --no-browser`. Certyfikat musi obejmować używany adres IP i być zaufany przez klienta. Login `editor`, hasło co najmniej 16 znaków podajesz przy starcie. Po pięciu błędach obowiązuje czasowa blokada danego IP do minuty. Użytkownicy tej instancji współdzielą sesję. Aktualizacje uruchamiaj lokalnie.
- Zwykły użytkownik może otwierać grafiki ze swoich katalogów i udziałów. Obca baza może wskazać prywatne zdjęcie. Przy odczycie z podwyższonymi uprawnieniami domyślne katalogi to `%ProgramData%\Jellyfin\Server\metadata` albo `/var/lib/jellyfin/metadata`, `/config/metadata`, `/metadata`. Dodatkowe katalogi podawaj przy starcie, np. `--image-dir /mnt/filmy --image-dir /mnt/seriale`. Wskaż rzeczywisty katalog. Nie zatwierdzaj całego dysku.
- JPEG, PNG, GIF, BMP i WebP do 50 MiB, 32 mln pikseli i 16384 pikseli na osi są zamieniane na statyczny PNG do 1600 pikseli na osi. Niedozwolone obrazy nie mają podglądu.
- Import do 32 GiB, także po rozpakowaniu SQL. Wymagane wolne miejsce na kopię roboczą i rezerwę. Limit wiersza lub polecenia SQL wynosi 16 mln znaków (16 × 1024²), a od Pythona 3.11 dodatkowy limit wartości SQLite to 16 MiB.
- Pobranie nowszej wersji przez edytor wymaga podpisu Ed25519 i zgodności SHA-256. W wersji roboczej bez skonfigurowanego klucza publicznego instalacja automatyczna jest zablokowana.

### Instalacja i odzyskiwanie

- Ręczny generator tworzy skrypt PowerShell `.ps1` dla Windows i `.sh` dla Linux/macOS. Przed użyciem sprawdź nazwę usługi i ścieżkę bazy oraz wykonaj kopię zapasową. Skrypt wymaga programu sqlite3.
- Wbudowane okna otwierają lokalny serwer edytora. Skrypty strony wymagają jednorazowego identyfikatora CSP. Zmiana języka i motywu zachowuje dotychczasowe ustawienia.
- Instalator Windows przygotowuje nową wersję w oddzielnym katalogu. Przy błędzie przenoszenia lub kontroli wersji próbuje przywrócić pliki programu. Nie zastępuje to kopii bazy. Wynik automatycznej aktualizacji znajdziesz w `%LOCALAPPDATA%\JellyfinDBEditor\updates.log`. Kod 42 oznacza niepełne odzyskanie. Zachowaj katalog `.jf-update-*` w folderze programu. Linux i macOS przekazują aktualizację instalatorowi systemowemu.
