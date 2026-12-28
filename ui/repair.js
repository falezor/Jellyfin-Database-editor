// Shared by the desktop editor and Cockpit. No database rows reach the UI.
function createRepair(language, apply) {
    const words = {
        en: ["Database Repair", "Checks database links. You can restore Jellyfin’s PLACEHOLDER, try to recover episode history or delete orphaned history including playback progress. Changes stay on the working copy until Upload. No media is restored or deleted.",
            "Foreign key violations", "Orphaned UserData rows", "Missing items", "Users", "Restore PLACEHOLDER",
            "Delete orphaned viewing history", "Recover unambiguous episode history (experimental)",
            "Matches IMDb, TVDB, season and episode. Existing history is never overwritten.",
            "Unsupported schema or conflicting system record. Inspection only.", "Upload or discard pending changes first.",
            "Review changes", "Cancel", "Apply to working copy", "Rows changed", "Remaining foreign key violations",
            "Deletion removes playback progress and watched status. Upload will create a backup.", "Present", "Missing", "Close"],
        pl: ["Naprawa bazy", "Sprawdza powiązania w bazie. Możesz przywrócić rekord PLACEHOLDER, spróbować odzyskać historię odcinków lub usunąć osierocone wpisy wraz z postępem oglądania. Do czasu wysłania zmian pracujesz na kopii. Filmy i odcinki nie są przywracane ani usuwane.",
            "Naruszenia kluczy obcych", "Osierocone wpisy UserData", "Brakujące elementy", "Użytkownicy", "Przywróć PLACEHOLDER",
            "Usuń osieroconą historię oglądania", "Odzyskaj jednoznacznie dopasowaną historię odcinków (eksperymentalne)",
            "Dopasowanie po IMDb, TVDB, sezonie i odcinku. Istniejąca historia nie zostanie nadpisana.",
            "Nieobsługiwany schemat lub konflikt rekordu systemowego. Tylko podgląd.", "Najpierw wyślij lub cofnij oczekujące zmiany.",
            "Przejrzyj zmiany", "Anuluj", "Zastosuj na kopii roboczej", "Zmienione wpisy", "Pozostałe naruszenia kluczy obcych",
            "Usunięcie kasuje postęp i oznaczenia obejrzenia. Przy wysyłaniu powstanie kopia zapasowa.", "Obecny", "Brak", "Zamknij"],
        de: ["Datenbank reparieren", "Prüft Verknüpfungen. Systemeintrag wiederherstellen oder verwaisten Wiedergabeverlauf löschen. Änderungen bleiben bis zum Upload in der Arbeitskopie. Medien bleiben unverändert.",
            "Fremdschlüsselfehler", "Verwaiste UserData-Einträge", "Fehlende Elemente", "Benutzer", "PLACEHOLDER wiederherstellen",
            "Verwaisten Verlauf löschen", "Eindeutigen Episodenverlauf wiederherstellen (experimentell)",
            "Abgleich nach IMDb, TVDB, Staffel und Episode. Vorhandener Verlauf bleibt erhalten.",
            "Schema nicht unterstützt oder Systemkonflikt. Nur Ansicht.", "Änderungen zuerst hochladen oder verwerfen.",
            "Änderungen prüfen", "Abbrechen", "Auf Arbeitskopie anwenden", "Geänderte Einträge", "Verbleibende Fremdschlüsselfehler",
            "Löscht Fortschritt und Wiedergabestatus. Beim Upload wird ein Backup erstellt.", "Vorhanden", "Fehlt", "Schließen"],
        fr: ["Réparer la base", "Vérifie les liens. Restaurez le repère système ou supprimez l’historique orphelin. Seule la copie change avant l’envoi. Les médias restent intacts.",
            "Erreurs de clé étrangère", "Lignes UserData orphelines", "Éléments absents", "Utilisateurs", "Restaurer PLACEHOLDER",
            "Supprimer l’historique orphelin", "Récupérer l’historique des épisodes identifiés sans ambiguïté (expérimental)",
            "Compare IMDb, TVDB, saison et épisode. L’historique existant est préservé.",
            "Schéma incompatible ou conflit système. Lecture seule.", "Envoyez ou annulez les modifications en attente.",
            "Vérifier", "Annuler", "Appliquer à la copie", "Lignes modifiées", "Erreurs de clé étrangère restantes",
            "Supprime la progression et le statut de lecture. Sauvegarde lors de l’envoi.", "Présent", "Absent", "Fermer"],
        es: ["Reparar base de datos", "Comprueba los vínculos. Restaura el registro del sistema o elimina el historial huérfano. Solo cambia la copia hasta la subida. No altera los medios.",
            "Errores de clave externa", "Filas huérfanas de UserData", "Elementos ausentes", "Usuarios", "Restaurar PLACEHOLDER",
            "Eliminar historial huérfano", "Recuperar historial de episodios inequívocos (experimental)",
            "Compara IMDb, TVDB, temporada y episodio. Conserva el historial existente.",
            "Esquema incompatible o conflicto del sistema. Solo lectura.", "Sube o descarta los cambios pendientes.",
            "Revisar cambios", "Cancelar", "Aplicar a la copia", "Filas modificadas", "Errores de clave externa restantes",
            "Borra el progreso y el estado de reproducción. La subida crea una copia de seguridad.", "Presente", "Ausente", "Cerrar"],
        it: ["Ripara database", "Controlla i collegamenti. Ripristina la voce di sistema o elimina la cronologia orfana. Prima del caricamento cambia solo la copia. I media restano intatti.",
            "Violazioni di chiave esterna", "Righe UserData orfane", "Elementi mancanti", "Utenti", "Ripristina PLACEHOLDER",
            "Elimina la cronologia orfana", "Recupera la cronologia degli episodi identificati con certezza (sperimentale)",
            "Confronta IMDb, TVDB, stagione ed episodio. Mantiene la cronologia esistente.",
            "Schema non supportato o conflitto di sistema. Sola lettura.", "Carica o annulla le modifiche in sospeso.",
            "Verifica modifiche", "Annulla", "Applica alla copia", "Righe modificate", "Violazioni di chiave esterna rimaste",
            "Elimina avanzamento e stato di visione. Il caricamento crea un backup.", "Presente", "Mancante", "Chiudi"],
        nl: ["Database herstellen", "Controleert koppelingen. Herstel het systeemrecord of verwijder verweesde kijkgeschiedenis. Tot de upload verandert alleen de werkkopie. Media blijven intact.",
            "Fouten in verwijzende sleutels", "Verweesde UserData-rijen", "Ontbrekende items", "Gebruikers", "PLACEHOLDER herstellen",
            "Verweesde kijkgeschiedenis verwijderen", "Eenduidige afleveringsgeschiedenis herstellen (experimenteel)",
            "Vergelijkt IMDb, TVDB, seizoen en aflevering. Bestaande geschiedenis blijft behouden.",
            "Onbekend schema of systeemconflict. Alleen lezen.", "Upload of verwerp eerst openstaande wijzigingen.",
            "Wijzigingen bekijken", "Annuleren", "Toepassen op werkkopie", "Gewijzigde rijen", "Resterende sleutelfouten",
            "Verwijdert voortgang en kijkstatus. Upload maakt een back-up.", "Aanwezig", "Ontbreekt", "Sluiten"],
        ru: ["Восстановление базы", "Проверяет связи. Можно восстановить системную запись или удалить историю без привязки. До отправки меняется только копия. Медиа не затрагиваются.",
            "Ошибки внешних ключей", "Строки UserData без привязки", "Отсутствующие элементы", "Пользователи", "Восстановить PLACEHOLDER",
            "Удалить историю без привязки", "Восстановить историю однозначно найденных серий (экспериментально)",
            "Сверяются IMDb, TVDB, сезон и серия. Существующая история сохраняется.",
            "Неизвестная схема или конфликт системной записи. Только чтение.", "Сначала отправьте или отмените изменения.",
            "Проверить изменения", "Отмена", "Применить к копии", "Изменено строк", "Осталось ошибок внешних ключей",
            "Удаляет прогресс и статус просмотра. При отправке создаётся резервная копия.", "Есть", "Отсутствует", "Закрыть"]
    };
    const button = document.getElementById("repair");
    const help = document.getElementById("repairHelp");
    const tip = document.getElementById("repairTip");
    const dialog = document.getElementById("repairDialog");
    const t = i => (words[language()] || words.en)[i];
    function translate() {
        button.textContent = t(0);
        dialog.setAttribute("aria-label", t(0));
        help.setAttribute("aria-label", t(0) + " ?");
        tip.textContent = t(1);
    }
    function hide() { tip.hidden = true; }
    function show() {
        const rect = help.getBoundingClientRect();
        tip.hidden = false;
        tip.style.left = Math.max(8, Math.min(rect.left, innerWidth-tip.offsetWidth-8)) + "px";
        tip.style.top = (rect.bottom + tip.offsetHeight + 10 < innerHeight ?
            rect.bottom + 5 : Math.max(6, rect.top-tip.offsetHeight-5)) + "px";
    }
    help.onmouseenter = help.onfocus = help.onclick = show;
    help.onmouseleave = help.onblur = hide;
    document.addEventListener("keydown", e => { if (e.key === "Escape") hide(); });
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    function add(parent, tag, text) {
        const child = document.createElement(tag);
        if (text !== undefined) child.textContent = text;
        parent.append(child);
        return child;
    }
    function start() {
        hide();
        dialog.replaceChildren();
        add(dialog, "h2", t(0));
        if (!dialog.open) dialog.showModal();
    }
    function actions(closeText, nextText, fn) {
        const bar = add(dialog, "footer");
        add(bar, "button", closeText).onclick = () => dialog.close();
        if (!nextText) return;
        const next = add(bar, "button", nextText);
        next.className = "primary";
        next.onclick = fn;
        return next;
    }
    function line(title, value) {
        const row = add(dialog, "div", title);
        add(row, "strong", String(value));
    }
    function review(plan, remaining) {
        start();
        if (plan.placeholder) line(t(6), 1);
        if (plan.mode !== "none") line(t(plan.mode === "purge" ? 7 : 8), plan.total-Number(plan.placeholder));
        if (plan.mode === "purge") add(dialog, "p", t(17)).className = "repairRisk";
        if (remaining !== undefined) {
            line(t(15), plan.total);
            line(t(16), remaining);
            actions(t(20));
        } else {
            add(dialog, "p", t(1));
            actions(t(13), t(14), () => { dialog.close(); apply(plan); });
        }
        dialog.querySelector("footer button").focus();
    }
    function scan(report, pending) {
        start();
        line(t(2), report.violations);
        const supported = ["missing","present"].includes(report.state);
        if (supported) {
            line("PLACEHOLDER", t(report.state === "missing" ? 19 : 18));
            line(t(3), report.orphans);
            line(t(4), report.items);
            line(t(5), report.users);
        }
        if (!supported || pending || (!report.orphans && report.state === "present")) {
            if (!supported || pending) add(dialog,"p",t(!supported ? 10 : 11));
            actions(t(20));
            return;
        }
        function option(text, count, checked) {
            const label = add(dialog,"label");
            const box = add(label,"input");
            box.type = "checkbox";
            box.checked = !!count && checked;
            box.disabled = !count;
            label.append(text + " (" + count + ")");
            return box;
        }
        const system = option(t(6), Number(report.state === "missing"), true);
        const purge = option(t(7), report.orphans, true);
        const recover = option(t(8), report.recoverable, false);
        add(dialog,"p",t(9));
        const warning = add(dialog,"p",t(17));
        warning.className = "repairRisk";
        const next = actions(t(13), t(12), () => review({
            placeholder: system.checked, digest: report.digest,
            mode: purge.checked ? "purge" : recover.checked ? "recover" : "none",
            total: Number(system.checked) + (purge.checked ? report.orphans : recover.checked ? report.recoverable : 0)
        }));
        function update() {
            if (this === recover && recover.checked) purge.checked = false;
            if (this === purge && purge.checked) recover.checked = false;
            warning.hidden = !purge.checked;
            next.disabled = !(system.checked || purge.checked || recover.checked);
        }
        system.onchange = purge.onchange = recover.onchange = update;
        update();
    }
    translate();
    return {translate, scan, review, close: () => dialog.close(), title: () => t(0), backup: () => t(17)};
}
