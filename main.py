"""
main.py — Command-line entry point.

Gebruik:
    python main.py init          # database aanmaken
    python main.py sync          # volledige sync (pull boeken, pull orders, push wijzigingen)
    python main.py pull-books
    python main.py pull-orders
    python main.py push-books
    python main.py pull-images [aantal]   # afbeeldingen ophalen voor een batch boeken (standaard 200)
    python main.py pull-main-images [aantal]   # hoofdfoto (og:image) ophalen voor een batch boeken (standaard 200)
    python main.py push-uploaded-images   # eigen geüploade afbeeldingen naar Boekwinkeltjes pushen
    python main.py pull-uploaded-images   # checken of gepushte afbeeldingen zijn verwerkt, en zo ja lokaal bevestigen
    python main.py quick-stock-sync       # lichte, snelle synchronisatie van alleen de voorraad (Boekwinkeltjes + Bol)
    python main.py test-bol-economic-operator   # veilige test: zoekt alleen de marktdeelnemer-ID op, verandert niets
    python main.py watchdog [test]       # waakhond: mailt als de synchronisatie te lang stilstaat; met 'test' een proefbericht
    python main.py reclaim-space [rapport]  # geeft lege ruimte terug aan de database; verwijdert geen gegevens (met 'rapport' alleen een rapport)
    python main.py check-storage [test]  # opslagcontrole: mailt bij 90/95/98/100% van de limiet; met 'test' een proefbericht
    python main.py photo-vacuum [real]   # fotostofzuiger: proefrun, of met 'real' echt afbeeldingsbestanden opruimen
    python main.py test-bol-offers-v11 [write-noop]   # veilige controle van Bol's aanbiedingen-API v11 (alleen lezen)
    python main.py push-new-books-to-bol  # ALLEEN nieuwe boeken (via de app aangemaakt) naar Bol pushen, verder niets
    python main.py drip-push-new-books    # druppelsgewijs (max 1 per interval, alleen in drukke perioden) nieuwe boeken naar Boekwinkeltjes
    python main.py backfill-shipping-format [real] [briefpost pakketpost]   # eenmalig: verzendformaat bij Boekwinkeltjes vullen (zonder 'real' een proefrun)
    python main.py update-legacy-shipping-cost [real] [briefpost]   # eenmalig: oude briefpost-verzendkosten (3,75/1,40) naar de huidige briefpost (zonder 'real' een proefrun)
    python main.py compare-main-images [aantal]   # alleen lezen: vergelijkt eerdere en huidige foto's per boek, schrijft hoofdafbeelding_controle.csv
    python main.py webshop-publish <full|catalog> [ja] [max_minuten]   # webshop: orders overnemen, site bouwen, via SFTP uploaden (zonder 'ja' een proefrun)
    python main.py send-daily-csv-export  # stuurt een e-mail met boeken.csv en orders.csv als back-up
    python main.py send-daily-todo        # stuurt de dagelijkse mail "Vandaag te doen in de boekwinkel" (met actuele aantallen)
    python main.py send-weekly-status     # maakt de wekelijkse status-PDF met alle grafieken van Home (Dropbox /Status + e-mail)
"""

import re
import sys

from db import init_db
import bol_client
import sync


def _met_herhaling(functie, pogingen=3, wacht=20):
    """Voert functie uit en probeert het opnieuw bij een deadlock in de database (twee jobs die tegelijk dezelfde boeken wijzigen,
    of een SQL die je zelf in Supabase draait). Alles wat de sync doet is herhaalbaar: wat al is verwerkt wordt bij de volgende poging overgeslagen."""
    import time
    import psycopg2.errors
    for poging in range(1, pogingen + 1):
        try:
            return functie()
        except psycopg2.errors.DeadlockDetected as e:
            if poging == pogingen:
                raise
            print(f"Deadlock in de database (poging {poging} van {pogingen}); over {wacht} seconden opnieuw. {str(e).splitlines()[0]}")
            time.sleep(wacht)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return

    command = sys.argv[1]

    if command == "init":
        init_db()
        print("Database geïnitialiseerd.")
    elif command == "sync":
        result = _met_herhaling(sync.full_sync)
        print(f"Sync klaar: {result}")
    elif command == "pull-books":
        n = _met_herhaling(sync.pull_books)
        print(f"{n} boeken opgehaald.")
    elif command == "pull-orders":
        n = sync.pull_orders()
        print(f"{n} orders opgehaald.")
    elif command == "push-books":
        n = sync.push_pending_books()
        print(f"{n} boeken gepusht.")
    elif command == "push-new-books":
        n = sync.push_new_books()
        print(f"{n} nieuwe boeken aangemaakt.")
    elif command == "pull-images":
        limit = int(sys.argv[2]) if len(sys.argv) > 2 else 200
        result = sync.pull_images(limit=limit)
        print(f"Afbeeldingen-batch klaar: {result}")
    elif command == "pull-main-images":
        limit = int(sys.argv[2]) if len(sys.argv) > 2 else 200
        result = sync.pull_main_images(limit=limit)
        print(f"Hoofdfoto-batch klaar: {result}")
    elif command == "push-uploaded-images":
        n = sync.push_uploaded_images()
        print(f"{n} geüploade afbeeldingen gepusht.")
    elif command == "pull-uploaded-images":
        n = sync.pull_uploaded_book_images()
        print(f"{n} boek(en) met afbeeldingen bevestigd.")
    elif command == "quick-stock-sync":
        _met_herhaling(sync.quick_stock_sync)
        print("Snelle voorraadsync klaar.")
    elif command == "test-bol-economic-operator":
        # Veilige test: doet ALLEEN de opzoeking, maakt of wijzigt niets bij Bol.
        try:
            operator_id = bol_client.get_economic_operator_id_from_offers()
            if operator_id:
                print(f"Gevonden via je bestaande aanbiedingen: {operator_id}")
            else:
                print("Niet gevonden via je bestaande aanbiedingen — probeer de opzoeking op naam...")
                operator_id = bol_client.get_economic_operator_id(sync.BOL_ECONOMIC_OPERATOR_NAME)
                print(f"Gevonden! economicOperatorId voor '{sync.BOL_ECONOMIC_OPERATOR_NAME}': {operator_id}")
        except bol_client.BolAPIError as e:
            print(f"Mislukt: {e}")
    elif command == "watchdog":
        # Waakhond: mailt als de synchronisatie te lang stilstaat (en als het weer werkt, en elke maandag een overzicht).
        # Draait elk uur via GitHub's eigen tijdschema. Met 'test' komt alleen een proefbericht, zonder iets op te slaan.
        test_mail = len(sys.argv) > 2 and sys.argv[2] == "test"
        watchdog_lines, watchdog_failed = sync.watchdog_check(test_mail=test_mail)
        for line in watchdog_lines:
            print(line)
        if watchdog_failed:
            sys.exit(1)  # de workflow wordt dan rood: dit is een melding dat de waakhond zijn werk niet kon doen
    elif command == "reclaim-space":
        # Geeft lege ruimte terug aan de database (VACUUM FULL op book_uploaded_images) zonder iets te wissen
        # of te wijzigen. Met 'rapport' alleen een rapport, zonder iets te herschrijven.
        report_only = len(sys.argv) > 2 and sys.argv[2] == "rapport"
        for line in sync.reclaim_space(real=not report_only):
            print(line)
    elif command == "check-storage":
        # Opslagcontrole: mailt bij 90, 95, 98 en 100% van de limiet. Dit draait ook vanzelf als eerste stap
        # van elke volledige sync. Met 'test' komt er alleen een proefbericht, zonder iets op te slaan.
        test_mail = len(sys.argv) > 2 and sys.argv[2] == "test"
        for line in sync.check_storage_alerts(test_mail=test_mail):
            print(line)
    elif command == "photo-vacuum":
        # Fotostofzuiger: wist van oude foto's (die niet de voorkant zijn) het bestand, om de database
        # klein te houden. Zonder 'real' is het een proefrun: er wordt niets gewijzigd.
        real = len(sys.argv) > 2 and sys.argv[2] == "real"
        for line in sync.photo_vacuum(real=real):
            print(line)
    elif command == "test-bol-offers-v11":
        # Veilige controle van versie 11 van Bol's aanbiedingen-API: alleen lezen en vergelijken met
        # wat de app nu via versie 10 ziet. Met 'write-noop' wordt bij één aanbieding de voorraad
        # bijgewerkt naar precies het aantal dat er al staat (dus zonder iets te veranderen).
        write_noop = len(sys.argv) > 2 and sys.argv[2] == "write-noop"
        try:
            for line in bol_client.check_offers_v11(write_noop=write_noop):
                print(line)
        except bol_client.BolAPIError as e:
            print(f"Mislukt: {e}")
    elif command == "push-new-books-to-bol":
        # Draait ALLEEN het aanmaken van Bol-aanbiedingen voor nieuwe, via de app
        # aangemaakte boeken — de rest van de sync (orders, voorraad, enz.) draait niet mee.
        sync.push_new_books_to_bol()
        print("Klaar. Zie 'Laatste sync-runs' op Home (Bron: new_offers, Met: Bol) voor het resultaat.")
    elif command == "drip-push-new-books":
        sync.drip_push_new_books()
        print("Klaar (druppelt hooguit één boek per keer, en alleen tijdens de ingestelde drukke perioden).")
    elif command == "backfill-shipping-format":
        # Eenmalig: vult het nieuwe verplichte veld 'verzendformaat' bij Boekwinkeltjes voor bestaande boeken
        # (briefpost -> Brievenbuspakje, pakketpost -> Normaal pakket). Zonder 'real' is het een proefrun.
        # Optioneel daarachter de twee bedragen, bijvoorbeeld: backfill-shipping-format real 3.95 7.25
        args = sys.argv[2:]
        real = bool(args) and args[0] == "real"
        if real:
            args = args[1:]
        brief = float(args[0].replace(",", ".")) if len(args) >= 1 and args[0] else None
        pakket = float(args[1].replace(",", ".")) if len(args) >= 2 and args[1] else None
        for line in sync.backfill_shipping_format(real=real, briefpost=brief, pakketpost=pakket):
            print(line)
    elif command == "update-legacy-shipping-cost":
        # Eenmalig: boeken met de oude briefpost-verzendkosten (3,75 of 1,40) krijgen de huidige briefpost-kosten
        # en verzendformaat Brievenbuspakje, bij Boekwinkeltjes en lokaal. Zonder 'real' is het een proefrun.
        args = sys.argv[2:]
        real = bool(args) and args[0] == "real"
        if real:
            args = args[1:]
        brief = float(args[0].replace(",", ".")) if args and args[0] else None
        for line in sync.update_legacy_shipping_cost(real=real, briefpost=brief):
            print(line)
    elif command == "compare-main-images":
        # Alleen lezen: vergelijkt de foto's die wij eerder opsloegen met wat Boekwinkeltjes nu teruggeeft
        # en schrijft hoofdafbeelding_controle.csv. Optioneel een maximum aantal boeken, bijvoorbeeld: compare-main-images 50
        limit = int(sys.argv[2]) if len(sys.argv) >= 3 and sys.argv[2].strip() else None
        for line in sync.compare_main_images(limit=limit):
            print(line)
    elif command == "show-main-image":
        # Alleen lezen: toont per boeknummer de foto's (API), wat wij eerder opsloegen en de hoofdfoto op de boekpagina.
        # Bijvoorbeeld: show-main-image 245006264 245006265
        ids = [int(x) for x in re.split(r"[\s,;]+", " ".join(sys.argv[2:]).strip()) if x]
        for line in sync.show_main_image(ids):
            print(line)
    elif command == "explore-main-image-form":
        # Alleen lezen: laat zien welke links/formulieren de website heeft om de hoofdfoto in te stellen.
        # Bijvoorbeeld: explore-main-image-form 245006264
        for line in sync.explore_main_image_form(int(sys.argv[2])):
            print(line)
    elif command == "fix-main-images":
        # Zet bij boeken met meerdere foto's de laatste foto als hoofdafbeelding op de website van Boekwinkeltjes.
        # Argumenten: <echt: ja/nee> [maximum aantal te wijzigen boeken] [over te slaan boeknummers] [alleen deze boeknummers]
        # Zonder 'ja' is het een proefrun. Bijvoorbeeld: fix-main-images nee   of   fix-main-images ja 5
        def _ids(i):
            return [int(x) for x in re.split(r"[\s,;]+", sys.argv[i].strip()) if x] if len(sys.argv) > i else []
        execute = len(sys.argv) > 2 and sys.argv[2].strip().lower() in ("ja", "yes", "true")
        limit = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3].strip() else None
        for line in sync.fix_main_images(execute=execute, limit=limit, skip_ids=_ids(4), only_ids=_ids(5)):
            print(line)
    elif command == "webshop-publish":
        # Webshop: betaalde webshop-bestellingen overnemen, site bouwen en via SFTP uploaden.
        # Gebruik: python main.py webshop-publish <full|catalog> <ja|nee> [max_minuten]
        # Zonder 'ja' is het een proefrun: er wordt niets verwerkt of geüpload.
        from webshop.publish import publish
        mode = sys.argv[2] if len(sys.argv) > 2 else "full"
        if mode not in ("full", "catalog"):
            print("Eerste argument moet 'full' of 'catalog' zijn.")
            sys.exit(2)
        execute = len(sys.argv) > 3 and sys.argv[3].lower() in ("ja", "yes", "true", "1")
        minutes = int(sys.argv[4]) if len(sys.argv) > 4 else 120
        print("PROEFRUN: er wordt niets gewijzigd." if not execute else f"ECHTE RUN ({mode}).")
        result = publish(mode=mode, execute=execute, max_minutes=minutes)
        print(result)
        if execute and result.get("failed"):
            sys.exit(1)
    elif command == "restore-listing-dates":
        # Gebruik: python main.py restore-listing-dates <pad naar CSV met id en listing_date> [ja]
        if len(sys.argv) < 3:
            print("Geef het pad naar de CSV, bijv. herstel/boeken_2026-10-02.csv.")
            sys.exit(2)
        for line in sync.restore_listing_dates(sys.argv[2], execute=len(sys.argv) > 3 and sys.argv[3].lower() == "ja"):
            print(line)
    elif command == "backfill-bol-shipments":
        # Gebruik: python main.py backfill-bol-shipments [ja]   (zonder 'ja' is het een proefrun)
        for line in sync.backfill_bol_orders_from_shipments(execute=len(sys.argv) > 2 and sys.argv[2].lower() == "ja"):
            print(line)
    elif command == "push-bol-images":
        # Gebruik: python main.py push-bol-images [oude] [aantal]  — 'oude' neemt ook aanbiedingen mee die niet via de app zijn aangemaakt
        include_old = "oude" in sys.argv[2:]
        nums = [int(a) for a in sys.argv[2:] if a.isdigit()]
        print(f"{sync.push_images_to_bol(limit=nums[0] if nums else sync.BOL_IMAGES_PER_RUN, include_old=include_old)} boek(en) verstuurd.")
    elif command == "test-bol-images":
        # Gebruik: python main.py test-bol-images <boek-id> [ja]   (zonder 'ja' is het een proefrun)
        if len(sys.argv) < 3 or not sys.argv[2].strip().lstrip("-").isdigit():
            print("Geef het id van een boek dat op Bol staat, bijv. python main.py test-bol-images 12345 ja")
            sys.exit(2)
        for line in sync.test_bol_images(int(sys.argv[2]), execute=len(sys.argv) > 3 and sys.argv[3].lower() == "ja"):
            print(line)
    elif command == "weekly-stock-snapshot":
        # Legt het aantal actieve titels/exemplaren (totaal en op Bol) vast voor de weekgrafieken op Home.
        for line in sync.take_weekly_stock_snapshot():
            print(line)
    elif command == "send-daily-csv-export":
        sync.send_daily_csv_export()
        print("Dagelijkse CSV-back-up klaar (Dropbox, of anders per e-mail; zie 'Laatste sync-runs' op Home).")
    elif command == "send-daily-todo":
        import daily_todo
        daily_todo.run()
        print("Dagelijkse to-do-mail verstuurd.")
    elif command == "send-weekly-status":
        import weekly_status
        weekly_status.run()
        print("Wekelijkse status-PDF klaar.")
    else:
        print(f"Onbekend commando: {command}")
        print(__doc__)


if __name__ == "__main__":
    import api_client
    try:
        main()
    except api_client.BoekwinkeltjesBlockedError as e:
        print(f"\n{e}")
        try:  # zet de blokkade in de log, zodat het dashboard hem toont (mislukt dit, dan blijft het bij het GitHub-log)
            from db import get_connection
            _conn = get_connection()
            sync._log(_conn, "pull", "blokkade", "error", str(e))
            _conn.commit()
            _conn.close()
        except Exception as _log_err:
            print(f"Kon de blokkade niet in de log zetten: {_log_err}")
        sys.exit(1)
