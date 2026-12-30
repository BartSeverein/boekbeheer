"""
webshop/i18n.py — alle vaste teksten van de webshop in vier talen, plus de URL-regels per taal.

Eén bron voor alles: de generator (pages.py), c.js (de "js_"-teksten, via c.js zelf) en de PHP-scripts
(de "php_"- en "mail_"-teksten, via het gegenereerde i18n.php).

Nederlands staat op de hoofdadres (/boek/...), de andere talen onder /en/, /de/ en /fr/ met vertaalde padnamen
(/en/book/..., /de/buch/..., /fr/livre/...). Boektitels, auteurs en uitgevers worden nooit vertaald.
De beschrijvingen van boeken en de categorienamen gaan via DeepL (translate.py).
"""

import re
import zlib

LANGS = ("nl", "en", "de", "fr")
IDX = {l: i for i, l in enumerate(LANGS)}
LOCALE = {"nl": "nl_NL", "en": "en_GB", "de": "de_DE", "fr": "fr_FR"}
DEEPL_TARGET = {"en": "EN-GB", "de": "DE", "fr": "FR"}
LANG_LABEL = {"nl": "NL", "en": "EN", "de": "DE", "fr": "FR"}
LANG_NAME = {"nl": "Nederlands", "en": "English", "de": "Deutsch", "fr": "Français"}

# sleutel: (nl, en, de, fr)
T = {
    # --- gedeeld skelet
    "p_search_ph": ("Zoek in boeken", "Search books", "Bücher durchsuchen", "Rechercher des livres"),
    "p_search_ph_cards": ("Zoek in kaarten", "Search postcards", "Ansichtskarten durchsuchen", "Rechercher des cartes postales"),
    "p_tab_books": ("Boeken", "Books", "Bücher", "Livres"),
    "p_tab_cards": ("Ansichtkaarten", "Postcards", "Ansichtskarten", "Cartes postales"),
    "p_tabs": ("Kies een winkel", "Choose a shop", "Shop wählen", "Choisir une boutique"),
    "p_search_btn": ("Zoek", "Search", "Suchen", "Chercher"),
    "p_terms": ("Voorwaarden, verzending en retour", "Terms and shipping", "Bedingungen und Versand", "Conditions et livraison"),
    "p_complaints": ("Klachten", "Complaints", "Beschwerden", "Réclamations"),
    "p_contact": ("Contact", "Contact", "Kontakt", "Contact"),
    "p_ct_company": ("Wat zijn de gegevens van mijn bedrijf?", "What are my company details?", "Wie lauten die Angaben zu meinem Unternehmen?", "Quelles sont les coordonnées de mon entreprise ?"),
    "p_ct_reach": ("Hoe kan je mij bereiken?", "How can you reach me?", "Wie können Sie mich erreichen?", "Comment pouvez-vous me joindre ?"),
    "p_ct_postal": ("Postadres", "Postal address", "Postanschrift", "Adresse postale"),
    "p_ct_notvisit": ("Let op: dit is geen bezoekadres of fysieke winkel!", "Please note: this is not a visiting address or a physical shop!",
                      "Bitte beachten Sie: Dies ist keine Besucheradresse und kein Ladengeschäft!", "Attention : ce n'est ni une adresse de visite ni un magasin physique !"),
    "p_ct_kvk": ("KvK", "Chamber of Commerce (KvK)", "Handelsregister (KvK)", "Chambre de commerce (KvK)"),
    "p_ct_vat": ("btw-nummer", "VAT no.", "USt-IdNr.", "N° de TVA"),
    "p_ct_phone": ("Tel", "Phone", "Tel", "Tél"),
    "p_ct_click": ("klik hier", "click here", "hier klicken", "cliquez ici"),
    "p_privacy": ("Privacy", "Privacy", "Datenschutz", "Confidentialité"),
    "p_cats": ("Categorieën", "Categories", "Kategorien", "Catégories"),
    "p_crumb": ("Kruimelpad", "Breadcrumb", "Brotkrümelnavigation", "Fil d'Ariane"),
    "p_paging": ("Paginering", "Pagination", "Seitennavigation", "Pagination"),
    "p_lang": ("Taal", "Language", "Sprache", "Langue"),
    "p_home": ("Home", "Home", "Startseite", "Accueil"),
    "p_more_cats": ("Alle categorieën", "All categories", "Alle Kategorien", "Toutes les catégories"),
    "p_more_cats_intro": ("Alle boekcategorieën. Sommige hebben subcategorieën om nog makkelijker te zoeken, je herkent die aan het lijst-icoon.",
                          "All book categories. Some have subcategories to make searching even easier; you can recognise them by the list icon.",
                          "Alle Buchkategorien. Manche haben Unterkategorien, damit Sie noch leichter suchen können; Sie erkennen sie am Listensymbol.",
                          "Toutes les catégories de livres. Certaines ont des sous-catégories pour chercher encore plus facilement ; vous les reconnaissez à l'icône de liste."),
    "p_show_photo": ("Toon foto {n}", "Show photo {n}", "Foto {n} anzeigen", "Afficher la photo {n}"),
    "p_about_nl": ("Over dit boek", "About this book (in Dutch)", "Über dieses Buch (auf Niederländisch)",
                   "À propos de ce livre (en néerlandais)"),
    "p_none": ("geen", "none", "keine", "aucun"),
    "p_other": ("overig", "other", "sonstige", "autres"),
    "p_tagline": ("Eindeloze variatie in buitengewone boeken: van de mooiste beelden tot de beste verhalen!",
                  "Endless variety in extraordinary books: from the most beautiful images to the best stories!",
                  "Endlose Vielfalt an außergewöhnlichen Büchern: von den schönsten Bildern bis zu den besten Geschichten!",
                  "Une variété infinie de livres extraordinaires : des plus belles images aux meilleures histoires !"),
    "p_title_suffix": ("boeken", "books", "Bücher", "livres"),
    "p_browse_cats": ("Bekijk categorieën", "Browse categories", "Kategorien ansehen", "Voir les catégories"),
    "p_about_me": ("Over mij", "About me", "Über mich", "À propos de moi"),
    "p_about_me_text": (
        "Ik ben Bart Severein. Een boekenliefhebber met boeken voor andere boekenliefhebbers. Door scherp te zijn op mooie kansen en door mijn brede netwerk van mensen die ook van boeken houden kan ik vaak de parels vinden die jij zoekt. Zo is langzaam een prachtige voorraad aan boeken ontstaan, met zorg opgeborgen en wachtend op een nieuwe lezer. Een eindeloze variatie in buitengewone boeken: van de mooiste beelden tot de beste verhalen!",
        "I'm Bart Severein. A book enthusiast with books for other book enthusiasts. By staying alert to good opportunities and thanks to my wide network of people who love books too, I can often find the gems you're looking for. That's how a beautiful stock of books has slowly grown, stored with care and waiting for a new reader. Endless variety in extraordinary books: from the most beautiful images to the best stories!",
        "Ich bin Bart Severein. Ein Bücherliebhaber mit Büchern für andere Bücherliebhaber. Dank eines wachen Blicks für schöne Gelegenheiten und dank meines breiten Netzwerks von Menschen, die ebenfalls Bücher lieben, finde ich oft die Perlen, nach denen Sie suchen. So ist nach und nach ein wunderbarer Bestand an Büchern entstanden, sorgfältig aufbewahrt und wartend auf einen neuen Leser. Eine endlose Vielfalt an außergewöhnlichen Büchern: von den schönsten Bildern bis zu den besten Geschichten!",
        "Je suis Bart Severein. Un amoureux des livres, avec des livres pour d'autres amoureux des livres. Grâce à un œil attentif aux belles occasions et grâce à mon vaste réseau de personnes qui aiment aussi les livres, je peux souvent dénicher les perles que vous cherchez. C'est ainsi qu'est né peu à peu un magnifique stock de livres, rangés avec soin et attendant un nouveau lecteur. Une variété infinie de livres extraordinaires : des plus belles images aux plus belles histoires !"),
    "p_close": ("Sluiten", "Close", "Schließen", "Fermer"),
    "p_newest": ("Nieuw binnen", "New arrivals", "Neu eingetroffen", "Nouveautés"),
    # --- categorie en paginering
    "p_page_n": ("(pagina {n})", "(page {n})", "(Seite {n})", "(page {n})"),
    "p_in_cat": ("Er zijn {total} boeken in deze categorie.", "There are {total} books in this category.",
                 "In dieser Kategorie gibt es {total} Bücher.", "Il y a {total} livres dans cette catégorie."),
    "p_own_books": ("Boeken in {label} zonder subcategorie ({total})", "Books in {label} without a subcategory ({total})",
                    "Bücher in {label} ohne Unterkategorie ({total})", "Livres dans {label} sans sous-catégorie ({total})"),
    "p_in_cat_one": ("Er is 1 boek in deze categorie (maar wel een mooie!).", "There is 1 book in this category (but a lovely one!).",
                     "In dieser Kategorie gibt es 1 Buch (aber ein schönes!).", "Il y a 1 livre dans cette catégorie (mais un beau !)."),
    "p_home_title": ("Tweedehands en nieuwe boeken kopen", "Buy second-hand and new books",
                     "Gebrauchte und neue Bücher kaufen", "Acheter des livres d'occasion et neufs"),
    # Beschrijving van de beginpagina in Google: {N} is het aantal boeken naar beneden afgerond op honderdtallen, {free} de zin over
    # gratis verzending (alleen Nederlands, anders leeg).
    "p_home_desc": ("Ruim {N} tweedehands en nieuwe boeken, van kunst en fotografie tot literatuur en spiritualiteit.{free} Persoonlijk verzonden door Bart Severein.",
                    "Over {N} second-hand and new books, from art and photography to literature and spirituality. Sent personally by Bart Severein.",
                    "Über {N} gebrauchte und neue Bücher, von Kunst und Fotografie bis zu Literatur und Spiritualität. Persönlich versendet von Bart Severein.",
                    "Plus de {N} livres d'occasion et neufs, de l'art et la photographie à la littérature et la spiritualité. Expédiés personnellement par Bart Severein."),
    "p_free_ship_desc": (" Gratis verzending in Nederland vanaf {amount}.", "", "", ""),
    "p_cat_title": ("{label} kopen{suffix}", "Buy {label}{suffix}", "{label} kaufen{suffix}", "Acheter {label}{suffix}"),
    "p_cat_intro_sub": ("{label}: een selectie tweedehands en nieuwe boeken binnen {parent}.",
                        "{label}: a selection of second-hand and new books within {parent}.",
                        "{label}: eine Auswahl gebrauchter und neuer Bücher aus {parent}.",
                        "{label} : une sélection de livres d'occasion et neufs dans {parent}."),
    "p_cat_intro_top": ("{label}: tweedehands en nieuwe boeken uit het aanbod van {shop}.",
                        "{label}: second-hand and new books from the range at {shop}.",
                        "{label}: gebrauchte und neue Bücher aus dem Angebot von {shop}.",
                        "{label} : livres d'occasion et neufs de l'offre de {shop}."),
    "p_photo_n": ("Foto {n} van {title}", "Photo {n} of {title}", "Foto {n} von {title}", "Photo {n} de {title}"),
    "p_sold": ("Dit boek is helaas verkocht.", "Sadly, this book has been sold.",
               "Dieses Buch ist leider verkauft.", "Ce livre a malheureusement été vendu."),
    "p_sold_more": ("Bekijk meer boeken in {cat}", "Browse more books in {cat}",
                    "Weitere Bücher in {cat} ansehen", "Voir d'autres livres dans {cat}"),
    "p_similar": ("Vergelijkbare boeken", "Similar books", "Ähnliche Bücher", "Livres similaires"),
    "p_more_all": ("Alle {total} boeken van {author}", "All {total} books by {author}", "Alle {total} Bücher von {author}", "Tous les {total} livres de {author}"),
    "p_author_h1": ("Boeken van {author}", "Books by {author}", "Bücher von {author}", "Livres de {author}"),
    "p_author_title": ("Boeken van {author}: tweedehands en nieuw ({total})", "Books by {author}: second-hand and new ({total})",
                       "Bücher von {author}: gebraucht und neu ({total})", "Livres de {author} : d'occasion et neufs ({total})"),
    "p_author_intro": ("Er zijn {total} boeken van {author} in mijn webshop.", "There are {total} books by {author} in my shop.",
                       "Es gibt {total} Bücher von {author} in meinem Shop.", "Il y a {total} livres de {author} dans ma boutique."),
    "p_cat_parent": ("Alle boeken in {parent}", "All books in {parent}", "Alle Bücher in {parent}", "Tous les livres dans {parent}"),
    "p_see_also": ("Kijk ook in {list}.", "Also take a look at {list}.", "Schauen Sie auch in {list}.", "Jetez aussi un œil à {list}."),
    "p_author_desc": ("Boeken van {author}: {total} titels{suffix}. Bekijk het aanbod van {shop}.",
                      "Books by {author}: {total} titles{suffix}. Browse the selection at {shop}.",
                      "Bücher von {author}: {total} Titel{suffix}. Entdecken Sie das Angebot von {shop}.",
                      "Livres de {author} : {total} titres{suffix}. Découvrez l'offre de {shop}."),
    "p_more_by": ("Meer van {author}", "More by {author}", "Mehr von {author}", "Plus de {author}"),
    "p_sold_meta": ("Verkocht. Bekijk vergelijkbare boeken bij {shop}.", "Sold. See similar books at {shop}.",
                    "Verkauft. Ähnliche Bücher finden Sie bei {shop}.", "Vendu. Découvrez des livres similaires chez {shop}."),
    "p_cat_desc": ("{label}: {total} boeken{suffix}. Bekijk het aanbod van {shop}.",
                   "{label}: {total} books{suffix}. Browse the range at {shop}.",
                   "{label}: {total} Bücher{suffix}. Entdecken Sie das Angebot von {shop}.",
                   "{label} : {total} livres{suffix}. Découvrez l'offre de {shop}."),
    "p_prev": ("← Vorige", "← Previous", "← Zurück", "← Précédent"),
    "p_next": ("Volgende →", "Next →", "Weiter →", "Suivant →"),
    "p_page_of": ("Pagina {p} van {n}", "Page {p} of {n}", "Seite {p} von {n}", "Page {p} sur {n}"),
    # --- boekpagina
    "l_author": ("Auteur", "Author", "Autor", "Auteur"),
    "l_publisher": ("Uitgever", "Publisher", "Verlag", "Éditeur"),
    "l_isbn": ("ISBN", "ISBN", "ISBN", "ISBN"),
    "l_lang": ("Taal", "Language", "Sprache", "Langue"),
    "l_notes": ("Bijzonderheden", "Condition notes", "Besonderheiten", "Particularités"),
    "l_cat": ("Categorie", "Category", "Kategorie", "Catégorie"),
    "p_share_lead": ("Deel dit boek via", "Share this book via", "Teile dieses Buch per", "Partagez ce livre par"),
    "p_share_wa": ("WhatsApp", "WhatsApp", "WhatsApp", "WhatsApp"),
    "p_share_mail": ("e-mail", "email", "E-Mail", "e-mail"),
    "p_share_of": ("of", "or", "oder", "ou"),
    "p_share_link": ("link", "link", "Link", "lien"),
    "p_share_msg": ("Ik deel dit boek graag met jou: ", "I'd like to share this book with you: ", "Ich teile dieses Buch gern mit dir: ",
                    "Je partage volontiers ce livre avec toi : "),
    "js_copied": ("Link gekopieerd!", "Link copied!", "Link kopiert!", "Lien copié !"),
    "p_about": ("Over dit boek", "About this book", "Über dieses Buch", "À propos de ce livre"),
    "p_in_stock": ("Op voorraad", "In stock", "Auf Lager", "En stock"),
    "p_copies": (" ({n} exemplaren)", " ({n} copies)", " ({n} Exemplare)", " ({n} exemplaires)"),
    "p_last_copy": (" (nog maar 1 exemplaar)", " (only 1 copy left)", " (nur noch 1 Exemplar)", " (plus qu'un exemplaire)"),
    "p_used": (", tweedehands", ", used", ", gebraucht", ", d'occasion"),
    "p_used_alone": ("Tweedehands", "Used", "Gebraucht", "D'occasion"),
    "p_ship_line": ("Verzendkosten {ship} (in Nederland).",
                    "Shipping {ship} (in the Netherlands; for other rates see Terms and shipping).",
                    "Versandkosten {ship} (in den Niederlanden; für andere Tarife siehe Bedingungen und Versand).",
                    "Frais de port {ship} (aux Pays-Bas ; pour les autres tarifs, voir Conditions et livraison)."),
    "p_free_bar": ("Gratis verzending in Nederland vanaf {amount}", "Free shipping in the Netherlands from {amount}",
                   "Kostenloser Versand in die Niederlande ab {amount}", "Livraison gratuite aux Pays-Bas à partir de {amount}"),
    "p_free_book": ("Bestel voor {amount} of meer en verzending in Nederland is gratis.",
                    "Order {amount} or more and shipping within the Netherlands is free.",
                    "Bestellen Sie für {amount} oder mehr, und der Versand in die Niederlande ist kostenlos.",
                    "Commandez pour {amount} ou plus et la livraison aux Pays-Bas est gratuite."),
    "js_free_left": ("Nog {amount} tot gratis verzending (Nederland).", "Add {amount} more for free shipping (Netherlands).",
                     "Noch {amount} bis zum kostenlosen Versand (Niederlande).", "Encore {amount} pour la livraison gratuite (Pays-Bas)."),
    "js_free_got": ("Je verzending is gratis (Nederland).", "Your shipping is free (Netherlands).",
                    "Ihr Versand ist kostenlos (Niederlande).", "Votre livraison est gratuite (Pays-Bas)."),
    "p_ship_line_one": ("Verzendkosten {ship}.", "Shipping {ship}.", "Versandkosten {ship}.", "Frais de port {ship}."),
    "p_plus": (" plus toeslag", " plus surcharge", " plus Zuschlag", " plus supplément"),
    "p_abroad": ("Dit tarief geldt voor Nederland; naar andere landen komt er een toeslag bij (zie Voorwaarden, verzending en retour).",
                 "This rate is for the Netherlands; other countries cost extra (see Terms and shipping).",
                 "Dieser Satz gilt für die Niederlande; für andere Länder kommt ein Aufschlag hinzu (siehe Bedingungen und Versand).",
                 "Ce tarif vaut pour les Pays-Bas ; un supplément s'ajoute pour les autres pays (voir Conditions et livraison)."),
    "p_add": ("In winkelwagen leggen", "Add to cart", "In den Warenkorb legen", "Ajouter au panier"),
    "p_view_cart": ("Bekijk winkelwagen", "View cart", "Warenkorb ansehen", "Voir le panier"),
    "p_by": (" van {author}", " by {author}", " von {author}", " de {author}"),
    "p_meta_book": ("{price}. Snel verzonden.", "{price}. Fast shipping.",
                    "{price}. Schneller Versand.", "{price}. Expédition rapide."),
    # --- zoeken, winkelwagen, afrekenen, bedankt, 404
    "p_search": ("Zoeken", "Search", "Suche", "Recherche"),
    "p_search_desc": ("Zoek in mijn aanbod van boeken.", "Search my range of books.",
                      "Durchsuchen Sie mein Angebot an Büchern.", "Parcourez mon offre de livres."),
    "p_more": ("Meer resultaten", "More results", "Weitere Ergebnisse", "Plus de résultats"),
    "p_cart": ("Winkelwagen", "Cart", "Warenkorb", "Panier"),
    "p_cart_desc": ("Je winkelwagen.", "Your cart.", "Ihr Warenkorb.", "Votre panier."),
    "p_nojs": ("Voor de winkelwagen is JavaScript nodig.", "The cart requires JavaScript.",
               "Für den Warenkorb wird JavaScript benötigt.", "Le panier nécessite JavaScript."),
    "p_checkout": ("Afrekenen", "Checkout", "Kasse", "Paiement"),
    "f_name": ("Naam", "Name", "Name", "Nom"),
    "f_email": ("E-mailadres", "Email address", "E-Mail-Adresse", "Adresse e-mail"),
    "f_street": ("Straat en huisnummer", "Street and house number", "Straße und Hausnummer", "Rue et numéro"),
    "f_postcode": ("Postcode", "Postcode", "Postleitzahl", "Code postal"),
    "f_city": ("Plaats", "City", "Ort", "Ville"),
    "f_country": ("Land", "Country", "Land", "Pays"),
    "f_note": ("Opmerking (optioneel)", "Note (optional)", "Anmerkung (optional)", "Remarque (facultatif)"),
    "f_website": ("Website", "Website", "Website", "Site web"),
    "p_agree": ("Door te betalen ga je akkoord met de {a}voorwaarden{/a}. Je rekent veilig af via Mollie (o.a. Wero).",
                "By paying you agree to the {a}terms{/a}. You pay securely via Mollie (e.g. Wero).",
                "Mit der Zahlung akzeptieren Sie die {a}Bedingungen{/a}. Sie bezahlen sicher über Mollie (z. B. Wero).",
                "En payant, vous acceptez les {a}conditions{/a}. Vous payez en toute sécurité via Mollie (par ex. Wero)."),
    "f_code": ("Kortingscode (optioneel)", "Discount code (optional)", "Rabattcode (optional)", "Code promo (facultatif)"),
    "f_code_apply": ("Toepassen", "Apply", "Einlösen", "Appliquer"),
    "f_pay": ("Betalen", "Pay", "Bezahlen", "Payer"),
    "p_order": ("Bestelling", "Order", "Bestellung", "Commande"),
    "p_order_desc": ("Status van je bestelling.", "Status of your order.", "Status Ihrer Bestellung.", "Statut de votre commande."),
    "p_keep_shopping": ("Verder winkelen", "Continue shopping", "Weiter einkaufen", "Continuer vos achats"),
    "p_404_alt": ("Een lege boekenplank met een briefje: 404, geen boeken gevonden", "An empty bookshelf with a note: 404, no books found",
                  "Ein leeres Bücherregal mit einem Zettel: 404, keine Bücher gefunden", "Une étagère vide avec un mot : 404, aucun livre trouvé"),
    "p_404_title": ("Pagina niet gevonden", "Page not found", "Seite nicht gefunden", "Page introuvable"),
    "p_404_text": ("Dit boek is mogelijk verkocht of de pagina bestaat niet meer. Zoek hierboven in het zoekvenster verder of kies hieronder een categorie.",
                   "This book may have been sold or the page no longer exists. Keep searching using the search box above or pick a category below.",
                   "Dieses Buch wurde möglicherweise verkauft oder die Seite existiert nicht mehr. Suchen Sie oben im Suchfeld weiter oder wählen Sie unten eine Kategorie.",
                   "Ce livre a peut-être été vendu ou la page n'existe plus. Poursuivez votre recherche dans la barre de recherche ci-dessus ou choisissez ci-dessous une catégorie."),
    "p_403_alt": ("Een omgevallen boekenkast met uitgevallen boeken en een briefje: 403, geen toegang", "A toppled bookcase with fallen books and a note: 403, no access",
                  "Ein umgekipptes Bücherregal mit herausgefallenen Büchern und einem Zettel: 403, kein Zugriff", "Une bibliothèque renversée aux livres tombés et un mot : 403, accès refusé"),
    "p_500_alt": ("Een omgevallen boekenkast met uitgevallen boeken en een briefje: 500, er ging iets mis", "A toppled bookcase with fallen books and a note: 500, something went wrong",
                  "Ein umgekipptes Bücherregal mit herausgefallenen Büchern und einem Zettel: 500, etwas ist schiefgelaufen", "Une bibliothèque renversée aux livres tombés et un mot : 500, une erreur est survenue"),
    "p_403_title": ("Geen toegang", "No access", "Kein Zugriff", "Accès refusé"),
    "p_403_text": ("Je hebt geen toegang tot deze pagina. Waarschijnlijk is het een tijdelijke fout aan mijn kant. Probeer het later nog eens, zoek hierboven of kies hieronder een categorie.",
                   "You do not have access to this page. It is probably a temporary problem on my side. Please try again later, search above or pick a category below.",
                   "Sie haben keinen Zugriff auf diese Seite. Wahrscheinlich handelt es sich um einen vorübergehenden Fehler auf meiner Seite. Versuchen Sie es später noch einmal, suchen Sie oben oder wählen Sie unten eine Kategorie.",
                   "Vous n'avez pas accès à cette page. Il s'agit probablement d'une erreur temporaire de mon côté. Réessayez plus tard, recherchez ci-dessus ou choisissez ci-dessous une catégorie."),
    "p_500_title": ("Er ging iets mis", "Something went wrong", "Etwas ist schiefgelaufen", "Une erreur est survenue"),
    "p_500_text": ("Er ging iets mis aan mijn kant. Probeer het over een paar minuten nog eens. Bestel je net, kijk dan eerst in je e-mail of de bestelling is gelukt voordat je opnieuw bestelt. Je kunt ondertussen gewoon verder kijken in een categorie.",
                   "Something went wrong on my side. Please try again in a few minutes. If you were just placing an order, check your email first to see whether it went through before you order again. Meanwhile you can keep browsing a category.",
                   "Auf meiner Seite ist etwas schiefgelaufen. Bitte versuchen Sie es in ein paar Minuten noch einmal. Wenn Sie gerade bestellt haben, prüfen Sie zuerst Ihre E-Mail, ob die Bestellung geklappt hat, bevor Sie erneut bestellen. Sie können inzwischen gern in einer Kategorie weiterstöbern.",
                   "Une erreur est survenue de mon côté. Réessayez dans quelques minutes. Si vous veniez de commander, vérifiez d'abord dans votre e-mail que la commande a bien été enregistrée avant de recommander. Vous pouvez entre-temps continuer à parcourir une catégorie."),
    # --- teksten in c.js
    "js_cart": ("Winkelwagen", "Cart", "Warenkorb", "Panier"),
    "js_in_cart": ("In winkelwagen gelegd", "Added to cart", "In den Warenkorb gelegt", "Ajouté au panier"),
    "js_add": ("In winkelwagen leggen", "Add to cart", "In den Warenkorb legen", "Ajouter au panier"),
    "js_card_gone": ("Niet meer beschikbaar:", "No longer available:", "Nicht mehr verfügbar:", "Plus disponible :"),
    "js_empty": ("Je winkelwagen is leeg.", "Your cart is empty.", "Ihr Warenkorb ist leer.", "Votre panier est vide."),
    "js_remove": ("Verwijder", "Remove", "Entfernen", "Retirer"),
    "js_books": ("Boeken", "Books", "Bücher", "Livres"),
    "js_shipping": ("Verzendkosten", "Shipping", "Versandkosten", "Frais de port"),
    "js_free": ("gratis", "free", "kostenlos", "gratuit"),
    "js_total": ("Totaal", "Total", "Gesamt", "Total"),
    "js_checkout": ("Afrekenen", "Checkout", "Zur Kasse", "Commander"),
    "js_more_books": ("Verder winkelen (boeken)", "Keep shopping", "Weiter einkaufen", "Continuer mes achats"),
    "js_more_cards": ("Verder winkelen (ansichtkaarten)", "Keep shopping (postcards)", "Weiter einkaufen (Ansichtskarten)", "Continuer mes achats (cartes postales)"),
    "js_sum": ("Totaal: {total} (boeken {sub} + verzending {ship})", "Total: {total} (books {sub} + shipping {ship})",
               "Gesamt: {total} (Bücher {sub} + Versand {ship})", "Total : {total} (livres {sub} + livraison {ship})"),
    "js_sum_disc": ("Totaal: {total} (boeken {sub} − korting {disc} + verzending {ship})",
                    "Total: {total} (books {sub} − discount {disc} + shipping {ship})",
                    "Gesamt: {total} (Bücher {sub} − Rabatt {disc} + Versand {ship})",
                    "Total : {total} (livres {sub} − remise {disc} + livraison {ship})"),
    "js_code_pct": ("Code {code} toegepast: {pct}% korting op de artikelen.", "Code {code} applied: {pct}% off items.",
                    "Code {code} eingelöst: {pct} % Rabatt auf Artikel.", "Code {code} appliqué : {pct} % de remise sur les articles."),
    "js_code_ship": ("Code {code} toegepast: gratis verzending.", "Code {code} applied: free shipping.",
                     "Code {code} eingelöst: versandkostenfrei.", "Code {code} appliqué : livraison gratuite."),
    "js_code_remove": ("Code verwijderen", "Remove code", "Code entfernen", "Retirer le code"),
    "js_wait": ("Even geduld...", "One moment...", "Einen Moment bitte...", "Un instant..."),
    "js_unexpected": ("Onverwacht antwoord van de server.", "Unexpected response from the server.",
                      "Unerwartete Antwort vom Server.", "Réponse inattendue du serveur."),
    "js_oops": ("Er ging iets mis. Probeer het opnieuw.", "Something went wrong. Please try again.",
                "Etwas ist schiefgelaufen. Bitte versuchen Sie es erneut.", "Une erreur s'est produite. Veuillez réessayer."),
    "js_noconn": ("Geen verbinding. Probeer het opnieuw.", "No connection. Please try again.",
                  "Keine Verbindung. Bitte versuchen Sie es erneut.", "Pas de connexion. Veuillez réessayer."),
    "js_abroad": ("Dit zijn de verzendkosten voor Nederland; naar andere landen zijn de kosten anders (zie Voorwaarden, verzending en retour).",
                  "This is the shipping for the Netherlands; for other countries the costs differ (see Terms and shipping).",
                  "Dies sind die Versandkosten für die Niederlande; für andere Länder fallen andere Kosten an (siehe Bedingungen und Versand).",
                  "Ce sont les frais pour les Pays-Bas ; pour les autres pays, les frais sont différents (voir Conditions et livraison)."),
    "js_t_none": ("Geen bestelling gevonden.", "No order found.", "Keine Bestellung gefunden.", "Aucune commande trouvée."),
    "js_t_paid": ("Bedankt! Je betaling is ontvangen. Je krijgt een bevestiging per e-mail. Kijk voor de zekerheid ook in de spambox of je een mail hebt ontvangen.",
                  "Thank you! I have received your payment. You will receive a confirmation by email. To be safe, please also check your spam folder to see if you received an email.",
                  "Vielen Dank! Ihre Zahlung ist eingegangen. Sie erhalten eine Bestätigung per E-Mail. Bitte prüfen Sie zur Sicherheit auch Ihren Spam-Ordner, ob Sie eine E-Mail erhalten haben.",
                  "Merci ! J'ai bien reçu votre paiement. Vous recevrez une confirmation par e-mail. Par précaution, vérifiez aussi votre dossier de courrier indésirable pour voir si vous avez reçu un e-mail."),
    "js_t_wait": ("Ik wacht op de bevestiging van je betaling...", "I am waiting for confirmation of your payment...",
                  "Ich warte auf die Bestätigung Ihrer Zahlung...", "J'attends la confirmation de votre paiement..."),
    "js_t_open": ("De betaling is nog niet bevestigd. Zodra die binnen is, krijg je een e-mail. Je winkelwagen blijft bewaard.",
                  "The payment has not been confirmed yet. Once it is, you will receive an email. Your cart is kept.",
                  "Die Zahlung ist noch nicht bestätigt. Sobald sie eingeht, erhalten Sie eine E-Mail. Ihr Warenkorb bleibt gespeichert.",
                  "Le paiement n'est pas encore confirmé. Dès qu'il le sera, vous recevrez un e-mail. Votre panier est conservé."),
    "js_t_failed": ("De betaling is niet gelukt of geannuleerd. Je winkelwagen is bewaard; je kunt het opnieuw proberen.",
                    "The payment failed or was cancelled. Your cart is kept; you can try again.",
                    "Die Zahlung ist fehlgeschlagen oder wurde abgebrochen. Ihr Warenkorb bleibt gespeichert; Sie können es erneut versuchen.",
                    "Le paiement a échoué ou a été annulé. Votre panier est conservé ; vous pouvez réessayer."),
    "js_t_err": ("Status niet op te halen. Controleer je e-mail voor de bevestiging.",
                 "Could not retrieve the status. Check your email for the confirmation.",
                 "Status konnte nicht abgerufen werden. Prüfen Sie Ihre E-Mails auf die Bestätigung.",
                 "Impossible de récupérer le statut. Vérifiez votre e-mail pour la confirmation."),
    "js_s_wait": ("Zoeken...", "Searching...", "Suche läuft...", "Recherche..."),
    "js_s_one": ("boek gevonden", "book found", "Buch gefunden", "livre trouvé"),
    "js_s_many": ("boeken gevonden", "books found", "Bücher gefunden", "livres trouvés"),
    "js_s_meant": ("Niets gevonden met die spelling. Resultaten voor", "Nothing found with that spelling. Results for",
                   "Mit dieser Schreibweise nichts gefunden. Ergebnisse für", "Aucun résultat avec cette orthographe. Résultats pour"),
    "js_s_trycat": ("Geen boeken gevonden, probeer het eens in de categorie", "No books found, try the category",
                    "Keine Bücher gefunden, versuchen Sie es in der Kategorie", "Aucun livre trouvé, essayez la catégorie"),
    "js_s_none": ("Geen boeken gevonden.", "No books found.", "Keine Bücher gefunden.", "Aucun livre trouvé."),
    "js_s_min": ("Vul minstens twee tekens in.", "Enter at least two characters.",
                 "Geben Sie mindestens zwei Zeichen ein.", "Saisissez au moins deux caractères."),
    "js_s_fail": ("Zoeken is nu niet mogelijk.", "Search is not available right now.",
                  "Die Suche ist derzeit nicht verfügbar.", "La recherche est momentanément indisponible."),
    # --- teksten in de PHP-scripts
    "php_invalid": ("Ongeldig verzoek.", "Invalid request.", "Ungültige Anfrage.", "Requête non valide."),
    "php_too_big": ("Verzoek te groot.", "Request too large.", "Anfrage zu groß.", "Requête trop volumineuse."),
    "php_retry": ("Er ging iets mis. Probeer het opnieuw.", "Something went wrong. Please try again.",
                  "Etwas ist schiefgelaufen. Bitte versuchen Sie es erneut.", "Une erreur s'est produite. Veuillez réessayer."),
    "php_too_many": ("Te veel pogingen. Probeer het over een paar minuten opnieuw.", "Too many attempts. Please try again in a few minutes.",
                     "Zu viele Versuche. Bitte versuchen Sie es in ein paar Minuten erneut.", "Trop de tentatives. Veuillez réessayer dans quelques minutes."),
    "php_required": ("Vul alle verplichte velden in.", "Please fill in all required fields.",
                     "Bitte füllen Sie alle Pflichtfelder aus.", "Veuillez remplir tous les champs obligatoires."),
    "php_email": ("Dit e-mailadres lijkt niet te kloppen.", "This email address doesn't look right.",
                  "Diese E-Mail-Adresse scheint nicht zu stimmen.", "Cette adresse e-mail semble incorrecte."),
    "php_postcode": ("Naar dit postcodegebied verzend ik helaas niet: de Canarische Eilanden, Ceuta en Melilla (Spanje), de Faeröer en Groenland (Denemarken), de Franse overzeese gebieden, Madeira en de Azoren (Portugal), Åland (Finland), Livigno en Campione d'Italia (Italië), Helgoland en Büsingen (Duitsland) en de Athos (Griekenland) vallen buiten mijn verzendgebied.",
                     "Unfortunately I do not ship to this postcode area: the Canary Islands, Ceuta and Melilla (Spain), the Faroe Islands and Greenland (Denmark), the French overseas territories, Madeira and the Azores (Portugal), the Åland Islands (Finland), Livigno and Campione d'Italia (Italy), Heligoland and Büsingen (Germany) and Mount Athos (Greece) are outside my shipping area.",
                     "In dieses Postleitzahlengebiet versende ich leider nicht: die Kanarischen Inseln, Ceuta und Melilla (Spanien), die Färöer und Grönland (Dänemark), die französischen Überseegebiete, Madeira und die Azoren (Portugal), die Åland-Inseln (Finnland), Livigno und Campione d'Italia (Italien), Helgoland und Büsingen (Deutschland) sowie der Berg Athos (Griechenland) liegen außerhalb meines Liefergebiets.",
                     "Je n'expédie malheureusement pas vers cette zone postale : les îles Canaries, Ceuta et Melilla (Espagne), les îles Féroé et le Groenland (Danemark), les territoires français d'outre-mer, Madère et les Açores (Portugal), les îles Åland (Finlande), Livigno et Campione d'Italia (Italie), Héligoland et Büsingen (Allemagne) ainsi que le mont Athos (Grèce) sont hors de ma zone de livraison."),
    "php_country": ("Ik verzend helaas niet naar dit land.", "Unfortunately I do not ship to this country.",
                    "Leider versende ich nicht in dieses Land.", "Je n'expédie malheureusement pas vers ce pays."),
    "php_cart_bad": ("Je winkelwagen is leeg of te groot.", "Your cart is empty or too large.",
                     "Ihr Warenkorb ist leer oder zu groß.", "Votre panier est vide ou trop volumineux."),
    "php_sold": ("Helaas, een of meer boeken zijn net verkocht. Ik heb ze uit je winkelwagen gehaald.",
                 "Sorry, one or more books have just been sold. I have removed them from your cart.",
                 "Leider wurden ein oder mehrere Bücher gerade verkauft. Ich habe sie aus Ihrem Warenkorb entfernt.",
                 "Désolé, un ou plusieurs livres viennent d'être vendus. Je les ai retirés de votre panier."),
    "php_prices": ("De prijzen zijn gewijzigd. Controleer je winkelwagen en probeer het opnieuw.",
                   "The prices have changed. Please check your cart and try again.",
                   "Die Preise haben sich geändert. Bitte prüfen Sie Ihren Warenkorb und versuchen Sie es erneut.",
                   "Les prix ont changé. Veuillez vérifier votre panier et réessayer."),
    "php_code_bad": ("Deze kortingscode is onbekend of niet meer geldig.", "This discount code is unknown or no longer valid.",
                     "Dieser Rabattcode ist unbekannt oder nicht mehr gültig.", "Ce code promo est inconnu ou n'est plus valable."),
    "php_pay_fail": ("Betalen is nu niet mogelijk. Probeer het later opnieuw.", "Payment is not possible right now. Please try again later.",
                     "Die Zahlung ist derzeit nicht möglich. Bitte versuchen Sie es später erneut.",
                     "Le paiement est momentanément impossible. Veuillez réessayer plus tard."),
    "php_error": ("Er ging iets mis. Probeer het later opnieuw.", "Something went wrong. Please try again later.",
                  "Etwas ist schiefgelaufen. Bitte versuchen Sie es später erneut.", "Une erreur s'est produite. Veuillez réessayer plus tard."),
    "php_search_min": ("Vul minstens twee tekens in.", "Enter at least two characters.",
                       "Geben Sie mindestens zwei Zeichen ein.", "Saisissez au moins deux caractères."),
    "php_search_fail": ("Zoeken is nu niet mogelijk.", "Search is not available right now.",
                        "Die Suche ist derzeit nicht verfügbar.", "La recherche est momentanément indisponible."),
    "php_desc": ("Bestelling #{id} bij {shop}", "Order #{id} at {shop}", "Bestellung #{id} bei {shop}", "Commande n°{id} chez {shop}"),
    # --- e-mail aan de klant
    "mail_subject": ("Bevestiging bestelling #{id}", "Order confirmation #{id}", "Bestellbestätigung #{id}", "Confirmation de la commande n°{id}"),
    "mail_greeting": ("Beste klant,", "Dear customer,", "Sehr geehrte Kundin, sehr geehrter Kunde,", "Cher client, chère cliente,"),
    "mail_thanks": ("Bedankt voor je bestelling #{id}.", "Thank you for your order #{id}.",
                    "Vielen Dank für Ihre Bestellung #{id}.", "Merci pour votre commande n°{id}."),
    "mail_ship": ("Verzendkosten", "Shipping", "Versandkosten", "Frais de port"),
    "mail_discount": ("Kortingscode {code}", "Discount code {code}", "Rabattcode {code}", "Code promo {code}"),
    "mail_daycode": ("Als dank voor je aankoop geef ik je {pct}% korting op de aanschafprijs van je volgende boek(en) op {site}.\n"
                     "Gebruik daarvoor de code: {code}\nDe code is een maand geldig, tot {until}",
                     "As a thank-you for your purchase, I'm giving you {pct}% off the price of your next book(s) at {site}.\n"
                     "Use this code: {code}\nThe code is valid for one month, until {until}",
                     "Als Dankeschön für Ihren Einkauf erhalten Sie {pct} % Rabatt auf den Preis Ihrer nächsten Bücher bei {site}.\n"
                     "Verwenden Sie dazu den Code: {code}\nDer Code ist einen Monat gültig, bis {until}",
                     "Pour vous remercier de votre achat, je vous offre {pct} % de réduction sur le prix de vos prochains livres sur {site}.\n"
                     "Utilisez pour cela le code : {code}\nLe code est valable un mois, jusqu'au {until}"),
    "mail_total": ("Totaal", "Total", "Gesamt", "Total"),
    "mail_addr": ("Verzendadres", "Shipping address", "Lieferadresse", "Adresse de livraison"),
    "mail_reply": ("Vragen over je bestelling? Stuur die gewoon als antwoord op deze e-mail.",
                   "Questions about your order? Just send them as a reply to this email.",
                   "Fragen zu Ihrer Bestellung? Senden Sie diese einfach als Antwort auf diese E-Mail.",
                   "Des questions sur votre commande ? Envoyez-les simplement en réponse à cet e-mail."),
    "mail_regards": ("Met vriendelijke groet,", "Kind regards,", "Mit freundlichen Grüßen", "Cordialement,"),
}

# Padnamen: sleutel -> (nl, en, de, fr)
SEG = {
    "book": ("boek", "book", "buch", "livre"),
    "category": ("categorie", "category", "kategorie", "categorie"),
    "author": ("auteur", "author", "autor", "auteur"),
    "page": ("pagina", "page", "seite", "page"),
    "search": ("zoeken", "search", "suche", "recherche"),
    "cart": ("winkelwagen", "cart", "warenkorb", "panier"),
    "checkout": ("afrekenen", "checkout", "kasse", "paiement"),
    "thanks": ("bedankt", "thanks", "danke", "merci"),
    "terms": ("voorwaarden", "terms", "bedingungen", "conditions"),
    "contact": ("contact", "contact", "kontakt", "contact"),
    "complaints": ("klachten", "complaints", "beschwerden", "reclamations"),
    "privacy": ("privacy", "privacy", "datenschutz", "confidentialite"),
    "morecats": ("overige-categorieen", "other-categories", "weitere-kategorien", "autres-categories"),
}
_NL_SEG = {v[0]: k for k, v in SEG.items()}

COUNTRY_NAMES = {
    "NL": ("Nederland", "Netherlands", "Niederlande", "Pays-Bas"),
    "BE": ("België", "Belgium", "Belgien", "Belgique"),
    "DE": ("Duitsland", "Germany", "Deutschland", "Allemagne"),
    "FR": ("Frankrijk", "France", "Frankreich", "France"),
    "LU": ("Luxemburg", "Luxembourg", "Luxemburg", "Luxembourg"),
    "AT": ("Oostenrijk", "Austria", "Österreich", "Autriche"),
    "IE": ("Ierland", "Ireland", "Irland", "Irlande"),
    "ES": ("Spanje", "Spain", "Spanien", "Espagne"),
    "IT": ("Italië", "Italy", "Italien", "Italie"),
    "DK": ("Denemarken", "Denmark", "Dänemark", "Danemark"),
    "SE": ("Zweden", "Sweden", "Schweden", "Suède"),
    "PL": ("Polen", "Poland", "Polen", "Pologne"),
    "PT": ("Portugal", "Portugal", "Portugal", "Portugal"),
    "GB": ("Verenigd Koninkrijk", "United Kingdom", "Vereinigtes Königreich", "Royaume-Uni"),
    "CH": ("Zwitserland", "Switzerland", "Schweiz", "Suisse"),
    "BG": ("Bulgarije", "Bulgaria", "Bulgarien", "Bulgarie"),
    "CY": ("Cyprus", "Cyprus", "Zypern", "Chypre"),
    "EE": ("Estland", "Estonia", "Estland", "Estonie"),
    "FI": ("Finland", "Finland", "Finnland", "Finlande"),
    "GR": ("Griekenland", "Greece", "Griechenland", "Grèce"),
    "HU": ("Hongarije", "Hungary", "Ungarn", "Hongrie"),
    "HR": ("Kroatië", "Croatia", "Kroatien", "Croatie"),
    "LV": ("Letland", "Latvia", "Lettland", "Lettonie"),
    "LT": ("Litouwen", "Lithuania", "Litauen", "Lituanie"),
    "MT": ("Malta", "Malta", "Malta", "Malte"),
    "RO": ("Roemenië", "Romania", "Rumänien", "Roumanie"),
    "SI": ("Slovenië", "Slovenia", "Slowenien", "Slovénie"),
    "SK": ("Slowakije", "Slovakia", "Slowakei", "Slovaquie"),
    "CZ": ("Tsjechië", "Czechia", "Tschechien", "Tchéquie"),
}

BOOK_LANGUAGES = {  # taalcode (zoals in de database, bijv. NL, de) -> (nl, en, de, fr)
    "nl": ("Nederlands", "Dutch", "Niederländisch", "Néerlandais"),
    "en": ("Engels", "English", "Englisch", "Anglais"),
    "de": ("Duits", "German", "Deutsch", "Allemand"),
    "fr": ("Frans", "French", "Französisch", "Français"),
    "es": ("Spaans", "Spanish", "Spanisch", "Espagnol"),
    "it": ("Italiaans", "Italian", "Italienisch", "Italien"),
    "la": ("Latijn", "Latin", "Latein", "Latin"),
    "fy": ("Fries", "Frisian", "Friesisch", "Frison"),
    "pt": ("Portugees", "Portuguese", "Portugiesisch", "Portugais"),
    "sv": ("Zweeds", "Swedish", "Schwedisch", "Suédois"),
    "da": ("Deens", "Danish", "Dänisch", "Danois"),
    "no": ("Noors", "Norwegian", "Norwegisch", "Norvégien"),
    "ru": ("Russisch", "Russian", "Russisch", "Russe"),
    "pl": ("Pools", "Polish", "Polnisch", "Polonais"),
    "cs": ("Tsjechisch", "Czech", "Tschechisch", "Tchèque"),
    "hu": ("Hongaars", "Hungarian", "Ungarisch", "Hongrois"),
    "el": ("Grieks", "Greek", "Griechisch", "Grec"),
    "tr": ("Turks", "Turkish", "Türkisch", "Turc"),
    "af": ("Afrikaans", "Afrikaans", "Afrikaans", "Afrikaans"),
    "id": ("Indonesisch", "Indonesian", "Indonesisch", "Indonésien"),
    "ja": ("Japans", "Japanese", "Japanisch", "Japonais"),
    "zh": ("Chinees", "Chinese", "Chinesisch", "Chinois"),
    "he": ("Hebreeuws", "Hebrew", "Hebräisch", "Hébreu"),
    "ar": ("Arabisch", "Arabic", "Arabisch", "Arabe"),
}
# Alternatieve schrijfwijzen in de database: Nederlandse namen, Engelse namen en 3-lettercodes.
_LANG_ALIAS = {}
for _code, _row in BOOK_LANGUAGES.items():
    _LANG_ALIAS[_code] = _code
    for _name in _row:
        _LANG_ALIAS[_name.lower()] = _code
_LANG_ALIAS.update({
    "dut": "nl", "nld": "nl", "vlaams": "nl", "flemish": "nl", "eng": "en", "ger": "de", "deu": "de", "fre": "fr", "fra": "fr",
    "spa": "es", "ita": "it", "lat": "la", "fry": "fy", "por": "pt", "swe": "sv", "dan": "da", "dk": "da", "nor": "no",
    "nb": "no", "nn": "no", "rus": "ru", "pol": "pl", "ces": "cs", "cze": "cs", "hun": "hu", "gre": "el", "ell": "el",
    "tur": "tr", "afr": "af", "ind": "id", "jpn": "ja", "jp": "ja", "chi": "zh", "zho": "zh", "heb": "he", "ara": "ar",
    "gb": "en", "us": "en", "uk": "en", "be": "nl",
})

# Slotzin van een auteurspagina, in elke taal 19 varianten. De variant hangt af van de auteur (vaste hash van de slug,
# geen toeval per build), zodat een pagina tussen twee runs identiek blijft: geen onnodige uploads en voor zoekmachines
# een stabiele pagina. {N} wordt "35" of, bij 10 of meer, "maar liefst 35" (in de eigen taal); {D} is hetzelfde, maar in de
# derde naamval (alleen Duits verschilt: "ganzen 35"); {a} is de auteursnaam; {de} (Frans) is "de " of "d'" voor een klinker.
AUTHOR_INTRO = {
    "nl": (
        "Er zijn {N} boeken van {a} in mijn webshop.",
        "Mijn actuele voorraad bevat {N} boeken van {a}.",
        "Je vindt hier momenteel een aanbod van {N} boeken van {a}.",
        "Er zijn op dit moment {N} exemplaren van {a} direct leverbaar.",
        "In mijn boekenkasten staan {N} titels van {a}.",
        "De webshop beschikt nu over {N} verschillende boeken van {a}.",
        "In deze categorie staan op dit moment {N} boeken van {a} online.",
        "Van {a}-boeken heb ik er nu {N} stuks in mijn webshop.",
        "Ik heb momenteel {N} boeken van {a} in het assortiment.",
        "Hier kun je nu {N} boeken van {a} bestellen.",
        "Ik heb {N} boeken van {a} op voorraad.",
        "Kies jouw favoriet uit de {N} boeken van {a} die nu online staan.",
        "Duik in mijn collectie en ontdek {N} prachtige boeken van {a}.",
        "Je kunt direct aan de slag met een keuze uit {N} boeken van {a}.",
        "Breid je verzameling uit met een van de {N} {a}-boeken in mijn winkel.",
        "Welke ontbreekt er nog? Je vindt hier {N} boeken van {a}.",
        "Neem gerust een kijkje tussen de {N} boeken van {a} die ik voor je klaar heb staan.",
        "Je hebt hier de keuze uit {N} boeken van {a}.",
        "Vind precies de {a} die je zoekt tussen deze {N} beschikbare boeken.",
    ),
    "en": (
        "There are {N} books by {a} in my webshop.",
        "My current stock includes {N} books by {a}.",
        "You'll currently find {N} books by {a} on offer here.",
        "Right now, {N} books by {a} are ready for immediate delivery.",
        "On my bookshelves you'll find {N} titles by {a}.",
        "The shop currently has {N} different books by {a}.",
        "At the moment, {N} books by {a} are online in this category.",
        "I now have {N} {a} books in my webshop.",
        "I currently have {N} books by {a} in my range.",
        "You can order {N} books by {a} here right now.",
        "I have {N} books by {a} in stock.",
        "Pick your favourite from {N} books by {a} that are online now.",
        "Dive into my collection and discover {N} wonderful books by {a}.",
        "You can get started right away with a choice of {N} books by {a}.",
        "Expand your collection with one of {N} {a} books in my shop.",
        "Which one are you still missing? Here you'll find {N} books by {a}.",
        "Feel free to browse through {N} books by {a} that I have ready for you.",
        "You have a choice of {N} books by {a} here.",
        "Find exactly the book by {a} you're looking for among {N} available books.",
    ),
    "de": (
        "Es gibt {N} Bücher von {a} in meinem Webshop.",
        "Mein aktueller Bestand umfasst {N} Bücher von {a}.",
        "Hier finden Sie derzeit {N} Bücher von {a} im Angebot.",
        "Aktuell sind {N} Bücher von {a} sofort lieferbar.",
        "In meinen Bücherregalen stehen {N} Titel von {a}.",
        "Der Webshop bietet derzeit {N} verschiedene Bücher von {a}.",
        "In dieser Kategorie sind im Moment {N} Bücher von {a} online.",
        "Von {a} habe ich jetzt {N} Bücher in meinem Webshop.",
        "Ich habe derzeit {N} Bücher von {a} im Sortiment.",
        "Hier können Sie jetzt {N} Bücher von {a} bestellen.",
        "Ich habe {N} Bücher von {a} auf Lager.",
        "Wählen Sie Ihren Favoriten unter {D} Büchern von {a}, die jetzt online sind.",
        "Stöbern Sie in meiner Sammlung und entdecken Sie {N} wunderbare Bücher von {a}.",
        "Sie können sofort loslegen mit einer Auswahl von {D} Büchern von {a}.",
        "Erweitern Sie Ihre Sammlung mit einem von {D} Büchern von {a} in meinem Shop.",
        "Welches fehlt Ihnen noch? Hier finden Sie {N} Bücher von {a}.",
        "Schauen Sie gern in {N} Bücher von {a} hinein, die ich für Sie bereithalte.",
        "Hier haben Sie die Wahl aus {D} Büchern von {a}.",
        "Finden Sie genau das Buch von {a}, das Sie suchen, unter {D} verfügbaren Büchern.",
    ),
    "fr": (
        "Il y a {N} livres {de}{a} dans ma boutique en ligne.",
        "Mon stock actuel compte {N} livres {de}{a}.",
        "Vous trouverez ici une offre actuelle de {N} livres {de}{a}.",
        "Actuellement, {N} livres {de}{a} sont livrables immédiatement.",
        "Dans mes bibliothèques, il y a {N} titres {de}{a}.",
        "La boutique propose actuellement {N} livres différents {de}{a}.",
        "Dans cette catégorie, {N} livres {de}{a} sont en ligne en ce moment.",
        "Des livres {de}{a}, j'en ai maintenant {N} dans ma boutique en ligne.",
        "J'ai actuellement {N} livres {de}{a} dans mon assortiment.",
        "Vous pouvez commander ici {N} livres {de}{a}.",
        "J'ai {N} livres {de}{a} en stock.",
        "Choisissez votre préféré parmi {N} livres {de}{a} actuellement en ligne.",
        "Plongez dans ma collection et découvrez {N} beaux livres {de}{a}.",
        "Vous pouvez vous lancer tout de suite avec un choix de {N} livres {de}{a}.",
        "Enrichissez votre collection avec un livre {de}{a} choisi parmi {N} titres dans ma boutique.",
        "Lequel vous manque encore ? Vous trouverez ici {N} livres {de}{a}.",
        "Jetez volontiers un œil à {N} livres {de}{a} que je garde à votre disposition.",
        "Vous avez ici le choix entre {N} livres {de}{a}.",
        "Trouvez exactement le livre {de}{a} que vous cherchez parmi {N} livres disponibles.",
    ),
}
AUTHOR_MANY = {"nl": "maar liefst {n}", "en": "as many as {n}", "de": "ganze {n}", "fr": "pas moins de {n}"}
AUTHOR_MANY_DAT = {"de": "ganzen {n}"}


def author_intro(lang, total, author, slug):
    variants = AUTHOR_INTRO.get(lang) or AUTHOR_INTRO["nl"]
    tpl = variants[zlib.crc32(slug.encode("utf-8")) % len(variants)]
    n, d = str(total), str(total)
    if total >= 10:
        n = AUTHOR_MANY.get(lang, "{n}").format(n=total)
        d = AUTHOR_MANY_DAT.get(lang, AUTHOR_MANY.get(lang, "{n}")).format(n=total)
    de = "d'" if (lang == "fr" and author[:1].lower() in "aeiouyàâéèêëîïôùûœ") else "de "
    return tpl.replace("{N}", n).replace("{D}", d).replace("{a}", author).replace("{de}", de)


def t(key, lang="nl", **kw):
    row = T[key]
    text = row[IDX.get(lang, 0)]
    return text.format(**kw) if kw else text


def prefix(lang):
    return "" if lang == "nl" else f"/{lang}"


def localize(path, lang):
    """Zet een Nederlands pad (/boek/x-1/, /categorie/a/pagina/2/, /zoeken/, /) om naar het pad in `lang`."""
    if lang == "nl":
        return path
    parts = [p for p in path.split("/") if p]
    if not parts:
        return f"/{lang}/"
    first = _NL_SEG.get(parts[0])
    if first:
        parts[0] = SEG[first][IDX[lang]]
    if len(parts) >= 3 and parts[-2] == "pagina" and parts[-1].isdigit():
        parts[-2] = SEG["page"][IDX[lang]]
    return f"/{lang}/" + "/".join(parts) + "/"


def country_name(code, lang):
    row = COUNTRY_NAMES.get(code)
    return row[IDX[lang]] if row else code


def book_language(value, lang):
    """Volledige taalnaam in `lang` (NL -> Nederlands / Dutch / Niederländisch / Néerlandais). Onbekend: waarde ongewijzigd."""
    raw = (value or "").strip()
    if not raw:
        return raw
    parts = [p.strip() for p in re.split(r"[/,;&+]", raw) if p.strip()]
    names = []
    for p in parts:
        code = _LANG_ALIAS.get(p.lower().rstrip("."))
        if not code:
            return raw
        name = BOOK_LANGUAGES[code][IDX[lang]]
        if name not in names:
            names.append(name)
    return ", ".join(names)


def js_strings(lang):
    return {k[3:]: v[IDX[lang]] for k, v in T.items() if k.startswith("js_")}


def php_data(langs, cfg):
    """Gegevens voor i18n.php: meldingen, mailteksten, paden en Mollie-taalcodes per taal."""
    msgs = {l: {k: v[IDX[l]] for k, v in T.items() if k.startswith(("php_", "mail_"))} for l in langs}
    paths = {
        "book": {l: localize("/boek/", l) for l in langs},
        "thanks": {l: localize("/bedankt/", l) for l in langs},
        "category": {l: localize("/categorie/", l) for l in langs},
    }
    return {"langs": list(langs), "msgs": msgs, "paths": paths, "locale": {l: LOCALE[l] for l in langs}}
