# Historia wersji — Jellyfin DB Editor

## 1.0.x

### 1.0.5 (2026-12-31)

- Aktualizator sprawdza podpis Ed25519 i SHA-256. Lokalna wersja `1.0.5.1` pomija `1.0.5` i przyjmie kolejne stabilne wydanie.
- Przy zapisie proste edycje metadanych przechodzą na świeżą kopię, jeśli Jellyfin nie zmienił edytowanych rekordów. Konflikt zachowuje kopię roboczą.
- Poprawiono start z Program Files, komunikaty kopii sesji, eksport historii, usuwanie plików WAL/SHM kopii roboczych i wykrywanie usługi po restarcie.
- Instalator Windows weryfikuje WebView2 i może wycofać nieudaną aktualizację. Dostęp LAN wymaga HTTPS i uwierzytelnienia.
- Zaostrzono kontrolę grafiki, importu danych i nawigacji.

### 1.0.4 (2026-12-28)

- **Naprawa bazy** sprawdza klucze obce na kopii roboczej, przywraca brakujący rekord PLACEHOLDER i pokazuje osierocone wpisy historii oglądania. Ich usunięcie wymusza backup przy wysyłaniu.
- Eksperymentalne odzyskiwanie historii korzysta z IMDb, TVDB, sezonu i odcinka. Pomija konflikty i nie odtwarza usuniętych pozycji biblioteki.
- Wzmocniono zabezpieczenia operacji administracyjnych Windows i ograniczono import SQL do tymczasowej bazy.

### 1.0.3 (2026-12-23)

- W ustawieniach można sprawdzać stabilne wydania codziennie lub ręcznie. Program weryfikuje sumę SHA-256 pobranego pliku.
- W zainstalowanej wersji Windows wybierz Zaktualizuj i uruchom ponownie. Po zgodzie UAC instalator pracuje bez kreatora, a edytor wraca do trybu USER.
- Historia pozwala eksportować i importować pliki .jfbackup zgodne z wtyczką Cockpit. Import nie przywraca bazy serwera.

### 1.0.2 (2026-12-21)

- **Usługi Windows i UAC.** Wykrytą usługę Jellyfin można uruchomić lub zatrzymać z okna Połączenie. Upload, Przywracanie i backup oryginału mogą wykonać operacje chronione po jednym monicie UAC. Upload pokazuje jedno potwierdzenie w aplikacji przed UAC.
- **Połączenie.** Edytor pamięta ostatni potwierdzony port Jellyfina. Otwarte okno ponawia sprawdzanie w tle co około pięć sekund, aż Jellyfin odpowie. Okno wyboru portu otwiera przycisk **Port…**.
- **Kopia robocza.** Menu pod prawym przyciskiem usuwa po potwierdzeniu tytuł razem z jego pozycjami w drzewie. Listy edycji i API chronią foldery strukturalne, generowane widoki i rekord zastępczy dla odłączonych danych UserData.
- **Interfejs Windows.** Import pliku otwiera kopię do edycji i eksportu przez systemowy wybór pliku. Etykieta USER lub ADMIN jest widoczna od startu. Wybrany motyw zapisuje się między uruchomieniami. Domyślny jest Auto, a Dark obowiązuje, gdy launcher otwiera przeglądarkę z powodu braku WebView2 Runtime.
- **Weryfikacja.** Przeszło 71 testów automatycznych. Wersje testowe sprawdzono ręcznie na Windows 10, Windows 11 i Windows Server.
- **Instalatory Windows.** Oba instalatory reagują podczas opcjonalnej instalacji WebView2. Wersja online pobiera podpisany instalator bez otwierania konsoli. Wersja offline zawiera środowisko x64.
- **Wydania desktopowe.** Na Linuksie oprócz pakietu Debiana dostępny jest AppImage x86_64. Na macOS można wybrać DMG lub PKG dla procesorów Apple lub Intel.

### 1.0.1 (2026-11-24)
- **Widoczność backupów:** okno Historii pokazuje folder ręcznych kopii i folder kopii roboczych oraz przyciski otwierające je w menedżerze plików.
- **Kopie robocze na liście:** kopie z przycisku **Backup kopii roboczej** dostają wpis w indeksie, są widoczne w **Ręcznych kopiach** i można je porównywać, przywracać oraz usuwać. Starsze nieindeksowane pliki są importowane automatycznie.
- **Unikalne ID backupów:** kopie utworzone w tej samej sekundzie dostają różne ID i nazwy w obu folderach.
- **Nazewnictwo i pakowanie:** UI, tytuł okna, metadane Windows, README i wpis `.desktop` w `.deb` używają spójnie **Jellyfin DB Editor**; techniczne nazwy pliku/pakietu pozostają `jellyfin-db-editor`.
- **Windows:** wykrywanie WebView2 korzysta z oficjalnego identyfikatora GUID. Wydanie zawierało wspólny instalator x86/x64 i paczkę przenośną x64.
- Testy: **52/52** źródłowe; zaktualizowane testy statyczne/API/GUI `.deb` i wszystkie joby CI pakowania przechodzą.

### 1.0.0 (2026-11-23)
- **Kamień milowy 1.0 — funkcjonalnie kompletne:** brak nowych funkcji użytkownika względem 0.10.0; to wydanie jakościowo-wersjonowe dla stabilnej linii.
- **Porównywanie baz:** nowe okno **Porównaj** porównuje obecną bazę z `.bak` lub innym `.db`. Pokazuje `+` wpisy tylko w B, `−` tylko w A i `~` zmienione, z różnicami pól (stara/nowa wartość) i diffem JSON dla `Data`; baner ostrzega o innej instancji Jellyfina.
- **Zarządzanie `.bak`:** konfigurowalny limit, prompt przy starcie po przekroczeniu, usuwanie z ADMIN/sudo i raport usuniętych/nieusuniętych plików.
- **UI i pakowanie:** motyw Auto/Jasny/Ciemny, stały wskaźnik ładowania, dwukolumnowe Ustawienia, zawijanie w Połączeniu, ciemne tło startowe i natywne okno z minimum 800×600.
- **Audyt portów:** launcher desktopowy bierze losowy wolny port na `127.0.0.1`; bezpośredni `--no-browser` używa 8099 z fallbackiem 8100–8108. Nie zajmuje portów Jellyfina 8096/8920 i nie koliduje z typowymi portami Sonarr/Radarr/Prowlarr, SMB, Cockpit i NFS.
- **Ekstensywne testy `.deb`:** walidacja pakietu, instalacja/reinstall/upgrade/remove/purge, CLI/launcher, API, Compare/`.bak`, GUI/WebKit pod Xvfb, bezpieczeństwo/uprawnienia, współbieżność i wydajność.
- Testy: **50/50** źródłowe; suite `.deb` **136 testów** (134 pass, 2 skip), install/CLI **134 pass/0 fail**; release `v1.0.0` z ZIP-em i `.deb`.
- Aktualizacja dokumentacji: powyższe zmiany.

## 0.9.x

### 0.9.0 (2026-11-20)
- **Podstawowa i zaawansowana edycja wpisów:** dwuklik na wierszu listy lub dowolnym rekordzie w widoku serialu/drzewa. Tryb podstawowy edytuje `Name`, `SortName`, `ProductionYear`, `IndexNumber`, `ParentIndexNumber` i `SeriesName`; **Zaawansowane** dodaje `Path`, `Data` JSON, referencje hierarchii oraz `ForcedSortName`/`OriginalTitle`, jeśli istnieją. `Data` musi być obiektem JSON, referencje muszą istnieć, cykle `ParentId` dowolnej długości są odrzucane, a `Id`/`Type` pozostają tylko do odczytu.
- **Ręczne kopie:** przycisk **Backup** w Historii kopiuje żywy oryginał bazy (z `-wal`/`-shm`); w trybie upload kopiuje kopię roboczą. Osobny przycisk **Backup kopii roboczej** zapisuje kopię roboczą w `backups/working-copy/` i jest wyszarzony, gdy nie ma zmian.
- **Przywracanie ręcznych kopii:** każda kopia ma **Przywróć**, z tymi samymi zabezpieczeniami co Upload (Jellyfin zatrzymany, uprawnienia, walidacja schematu, `quick_check`, opcjonalny `.bak`, atomowa podmiana).
- **Wymuszony stop przy backupie oryginału:** serwer odmawia backupu oryginału, gdy Jellyfin działa; UI zatrzymuje go najpierw i proponuje ponowne uruchomienie.
- **Automatyczny stop/start:** nowa opcja w Połączeniu pomija potwierdzenia stop/start (także ręcznego przycisku **Stop**) i uruchamia Jellyfina po Uploadzie, Przywracaniu lub backupie oryginału. Sam stop nadal jest wykonywany.
- **Zmiana folderu danych z Ustawień:** przenosi `history/` i `backups/` z postępem, waliduje cel i przeładowuje bazę z oryginału. Bazy w trybie upload trzeba najpierw wyeksportować albo wczytać ze ścieżki.
- Testy: 35/35; release `v0.9.0` z lekkim ZIP-em.
- Aktualizacja dokumentacji: powyższe zmiany.

## 0.7.x

### 0.7.6 (2026-11-20)
- Reset publicznej numeracji: linia main używa teraz 0.x.x.
- Release `v0.7.6` z lekkim ZIP-em.
