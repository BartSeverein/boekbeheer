<?php
// Melding bij nieuwe ansichtkaarten van een plaats (formulier op kaarten.severein.nl). Dubbele opt-in, alles in shop.sqlite op de server:
//   POST email, plaats, terug        -> bevestigingsmail (pas na klikken op de link wordt het adres gebruikt)
//   GET  ?b=<token>                  -> aanmelding bevestigen
//   GET  ?s=<token>                  -> afmelden: de rij met het e-mailadres wordt gewist
//   POST t=<sleutel>, nieuw=<json>   -> stuurt de meldingen; alleen aangeroepen door kaarten_site.py na het bijwerken van de site
require __DIR__ . '/lib.php';

function m_db() {
    $db = db_shop();
    $db->exec("CREATE TABLE IF NOT EXISTS meldingen (
        id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL, plaats TEXT NOT NULL, token TEXT UNIQUE NOT NULL,
        aangemeld_op INTEGER NOT NULL, bevestigingsmail_op INTEGER, bevestigd_op INTEGER, laatste_mail INTEGER,
        UNIQUE(email, plaats))");
    $kol = array_column($db->query('PRAGMA table_info(meldingen)')->fetchAll(), 'name');
    if (!in_array('omgeving', $kol, true)) { $db->exec('ALTER TABLE meldingen ADD COLUMN omgeving INTEGER NOT NULL DEFAULT 0'); }   // ook kaarten van plaatsen vlakbij
    return $db;
}

function m_cards_base() { return rtrim(((string)(cfg()['cards_base'] ?? '')) ?: 'https://kaarten.severein.nl', '/'); }

function m_page($titel, $html, $code = 200, $terug = '/') {
    http_response_code($code);
    header('Content-Type: text/html; charset=utf-8');
    header('X-Robots-Tag: noindex');
    $n = htmlspecialchars((string)cfg()['name'], ENT_QUOTES, 'UTF-8');
    echo '<!doctype html><html lang="nl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        . '<meta name="robots" content="noindex"><title>' . htmlspecialchars($titel, ENT_QUOTES, 'UTF-8') . ' | ' . $n . '</title>'
        . '<style>body{font-family:system-ui,Segoe UI,Arial,sans-serif;color:#1d1d1f;margin:0;background:#fff}main{max-width:38rem;margin:0 auto;padding:2rem 1rem}'
        . 'h1{font-size:1.5rem;color:#5a47c8}a{color:#5a47c8}.btn{display:inline-block;background:#9d8df1;color:#fff;padding:.5rem .9rem;border-radius:.4rem;text-decoration:none;font-weight:600}</style>'
        . '</head><body><main><h1>' . htmlspecialchars($titel, ENT_QUOTES, 'UTF-8') . '</h1>' . $html
        . '<p><a class="btn" href="' . htmlspecialchars(m_cards_base() . $terug, ENT_QUOTES, 'UTF-8') . '">Terug naar de ansichtkaarten</a></p></main></body></html>';
    exit;
}

function m_terug($raw) {
    $raw = (string)$raw;
    return preg_match('#^/(plaats|provincie|thema|periode)/[a-z0-9-]+/$#', $raw) ? $raw : '/';
}

function m_opruimen($db) {
    // Aanmeldingen die nooit zijn bevestigd verdwijnen na 14 dagen.
    $db->prepare('DELETE FROM meldingen WHERE bevestigd_op IS NULL AND aangemeld_op < ?')->execute([time() - 14 * 86400]);
}

function m_aanhef() {
    $u = (int)(new DateTime('now', new DateTimeZone('Europe/Amsterdam')))->format('G');
    return $u < 12 ? 'Goedemorgen' : ($u < 18 ? 'Goedemiddag' : 'Goedenavond');
}

function m_tekst_bevestig($plaats, $link, $omgeving = false) {
    return m_aanhef() . ",\n\nDit e-mailadres is opgegeven om een bericht te ontvangen zodra er ansichtkaarten van "
        . $plaats . ($omgeving ? " (en plaatsen in de buurt)" : "") . " zijn toegevoegd aan mijn webshop op " . preg_replace('#^https?://#', '', m_cards_base())
        . ".\n\nKlik op deze link om je aanmelding te bevestigen:\n" . $link
        . "\n\nHeb je je niet aangemeld? Dan hoef je niets te doen. Zonder bevestiging gebruik ik je e-mailadres niet en wis ik het na 14 dagen.\n\nVriendelijke kaartengroet,\nBart Severein\n";
}

function m_tekst_nieuw($plaats, $kaarten, $totaal, $plaats_url, $afmeld, $omgeving) {
    $een = $totaal === 1;
    $waar = $plaats . ($omgeving ? " en omgeving" : "");
    $t = m_aanhef() . ",\n\nEr " . ($een ? "is een ansichtkaart" : "zijn " . $totaal . " ansichtkaarten") . " van " . $waar . " toegevoegd aan mijn webshop:\n\n";
    foreach ($kaarten as $k) {
        $van = (mb_strtolower($k['plaats']) !== mb_strtolower($plaats)) ? " (" . $k['plaats'] . ")" : "";
        $t .= "- " . $k['titel'] . $van . ", € " . number_format((float)$k['prijs'], 2, ',', '.') . "\n  " . $k['url'] . "\n";
    }
    if ($totaal > count($kaarten)) { $t .= "\n... en nog " . ($totaal - count($kaarten)) . " kaarten. Alle kaarten van " . $plaats . ":\n" . $plaats_url . "\n"; }
    $t .= "\nVriendelijke kaartengroet,\nBart Severein\n\n--\nJe ontvangt deze mail omdat je je hebt aangemeld voor nieuwe ansichtkaarten van " . $waar
        . ".\nAfmelden (je e-mailadres wordt dan gewist): " . $afmeld . "\n";
    return $t;
}

$db = m_db();

// --- bevestigen / afmelden
if ($_SERVER['REQUEST_METHOD'] === 'GET') {
    $b = (string)($_GET['b'] ?? ''); $s = (string)($_GET['s'] ?? '');
    if (preg_match('/^[a-f0-9]{32}$/', $b)) {
        $st = $db->prepare('SELECT * FROM meldingen WHERE token = ?'); $st->execute([$b]); $r = $st->fetch();
        if (!$r) { m_page('Link niet meer geldig', '<p>Deze link is niet meer geldig. Misschien is de aanmelding al verlopen (na 14 dagen zonder bevestiging) of ingetrokken. Je kunt je opnieuw aanmelden op de pagina van de plaats.</p>', 404); }
        $db->prepare('UPDATE meldingen SET bevestigd_op = COALESCE(bevestigd_op, ?) WHERE id = ?')->execute([time(), $r['id']]);
        m_page('Aanmelding bevestigd', '<p>Bedankt! Zodra er nieuwe oude ansichtkaarten van ' . htmlspecialchars($r['plaats'], ENT_QUOTES, 'UTF-8') . ' bijkomen' . (!empty($r['omgeving']) ? ' (en van plaatsen in de buurt)' : '') . ', krijg je een mail. Onderaan elke mail staat een link om je weer af te melden.</p>');
    }
    if (preg_match('/^[a-f0-9]{32}$/', $s)) {
        $st = $db->prepare('SELECT * FROM meldingen WHERE token = ?'); $st->execute([$s]); $r = $st->fetch();
        if ($r) { $db->prepare('DELETE FROM meldingen WHERE id = ?')->execute([$r['id']]); }
        m_page('Je bent afgemeld', '<p>Je ontvangt geen berichten meer over nieuwe ansichtkaarten' . ($r ? ' van ' . htmlspecialchars($r['plaats'], ENT_QUOTES, 'UTF-8') : '') . '. Je e-mailadres is gewist.</p>');
    }
    m_page('Melding bij nieuwe ansichtkaarten', '<p>Aanmelden kan op de pagina van een plaats.</p>', 400);
}

// --- verzenden (alleen met sleutel)
if (isset($_POST['t'])) {
    header('Content-Type: application/json; charset=utf-8');
    $key = substr((string)(cfg()['data_dir'] ?? ''), 2);
    if ($key === '' || !hash_equals(hash('sha256', 'melding|' . $key), (string)$_POST['t'])) { http_response_code(403); echo '{"ok":false}'; exit; }
    @set_time_limit(180);
    m_opruimen($db);

    // beheer vanuit het dashboard (Gebruikersbeheer): lijst, wijzigen, wissen
    $actie = (string)($_POST['a'] ?? '');
    if ($actie === 'lijst') {
        $rijen = $db->query('SELECT id, email, plaats, omgeving, aangemeld_op, bevestigd_op, laatste_mail FROM meldingen ORDER BY plaats COLLATE NOCASE, email COLLATE NOCASE')->fetchAll();
        echo json_encode(['ok' => true, 'rijen' => $rijen]);
        exit;
    }
    if ($actie === 'opslaan') {
        $wijzig = json_decode((string)($_POST['wijzig'] ?? '[]'), true); $wis = json_decode((string)($_POST['wis'] ?? '[]'), true);
        $gewijzigd = 0; $gewist = 0; $fouten = 0;
        foreach ((array)$wis as $id) {
            $st = $db->prepare('DELETE FROM meldingen WHERE id = ?'); $st->execute([(int)$id]); $gewist += $st->rowCount();
        }
        foreach ((array)$wijzig as $w) {
            $pl = trim(preg_replace('/\s+/', ' ', (string)($w['plaats'] ?? '')));
            if ($pl === '' || mb_strlen($pl) > 80) { $fouten++; continue; }
            try {
                $st = $db->prepare('UPDATE meldingen SET plaats = ?, omgeving = ? WHERE id = ?');
                $st->execute([$pl, empty($w['omgeving']) ? 0 : 1, (int)($w['id'] ?? 0)]); $gewijzigd += $st->rowCount();
            } catch (Throwable $e) { $fouten++; }   // bijvoorbeeld: dit adres heeft die plaats al
        }
        echo json_encode(['ok' => true, 'gewijzigd' => $gewijzigd, 'gewist' => $gewist, 'fouten' => $fouten]);
        exit;
    }

    $nieuw = json_decode((string)($_POST['nieuw'] ?? '[]'), true);
    if (!is_array($nieuw)) { echo '{"ok":false,"error":"json"}'; exit; }
    $buren = []; foreach ((array)json_decode((string)($_POST['buren'] ?? '{}'), true) as $pl => $v) { $buren[mb_strtolower((string)$pl)] = (array)$v; }
    $perplaats = [];
    foreach ($nieuw as $groep) {
        $pl = trim((string)($groep['plaats'] ?? '')); if ($pl === '') { continue; }
        $perplaats[mb_strtolower($pl)] = ['plaats' => $pl, 'url' => (string)($groep['url'] ?? ''), 'kaarten' => (array)($groep['kaarten'] ?? [])];
    }
    $verzonden = 0; $mislukt = 0; $wacht = 0; $max = 300; $tussenruimte = 7 * 86400;
    foreach ($db->query('SELECT * FROM meldingen WHERE bevestigd_op IS NOT NULL ORDER BY id')->fetchAll() as $r) {
        $eigen = mb_strtolower($r['plaats']);
        $bronnen = [$eigen];
        $bron = $buren[$eigen] ?? [];
        $plaats_url = $perplaats[$eigen]['url'] ?? ((string)($bron['url'] ?? '') ?: m_cards_base());
        if (!empty($r['omgeving'])) { foreach ((array)($bron['buren'] ?? []) as $b) { $bronnen[] = mb_strtolower((string)$b); } }
        // Wat is nieuw voor deze persoon: kaarten die voor het eerst zijn doorgegeven na zijn vorige mail (of na zijn bevestiging).
        $vanaf = max((int)$r['laatste_mail'], (int)$r['bevestigd_op']);
        $kaarten = []; $ander = false;
        foreach ($bronnen as $i => $bl) {
            if (!isset($perplaats[$bl])) { continue; }
            foreach ($perplaats[$bl]['kaarten'] as $k) {
                if ((int)($k['sinds'] ?? 0) > $vanaf) { $k['plaats'] = $perplaats[$bl]['plaats']; $kaarten[] = $k; if ($i > 0) { $ander = true; } }
            }
        }
        if (!$kaarten) { continue; }
        if ($r['laatste_mail'] && time() - (int)$r['laatste_mail'] < $tussenruimte) { $wacht++; continue; }
        if ($verzonden + $mislukt >= $max) { break; }
        $totaal = count($kaarten); $getoond = array_slice($kaarten, 0, 25);
        $afmeld = cfg()['base_url'] . '/melding.php?s=' . $r['token'];
        $onderwerp = ($totaal === 1 ? 'Nieuwe ansichtkaart van ' : 'Nieuwe ansichtkaarten van ') . $r['plaats'] . ($ander ? ' en omgeving' : '');
        $tekst = m_tekst_nieuw($r['plaats'], $getoond, $totaal, $plaats_url, $afmeld, $ander);
        if (send_mail($r['email'], $onderwerp, $tekst, mail_html_van_tekst($tekst))) {
            $verzonden++;
            $db->prepare('UPDATE meldingen SET laatste_mail = ? WHERE id = ?')->execute([time(), $r['id']]);
        } else { $mislukt++; }
    }
    echo json_encode(['ok' => true, 'verzonden' => $verzonden, 'mislukt' => $mislukt, 'wacht' => $wacht, 'max' => $max]);
    exit;
}

// --- aanmelden (formulier)
$plaats = trim(preg_replace('/\s+/', ' ', (string)($_POST['plaats'] ?? '')));
$email = trim((string)($_POST['email'] ?? ''));
$terug = m_terug($_POST['terug'] ?? '/');
$omgeving = empty($_POST['omgeving']) ? 0 : 1;
if (!empty($_POST['website'])) { m_page('Bijna klaar', '<p>Controleer je mailbox.</p>', 200, $terug); }   // verborgen veld ingevuld: waarschijnlijk een robot
if ($plaats === '' || mb_strlen($plaats) > 80 || !filter_var($email, FILTER_VALIDATE_EMAIL) || strlen($email) > 120) {
    m_page('Aanmelden niet gelukt', '<p>Controleer je e-mailadres en probeer het opnieuw.</p>', 400, $terug);
}
$ip = (string)($_SERVER['REMOTE_ADDR'] ?? '');
$db->prepare('DELETE FROM ratelimit WHERE ts < ?')->execute([time() - 3600]);
$st = $db->prepare('SELECT COUNT(*) FROM ratelimit WHERE ip = ?'); $st->execute(['mel|' . $ip]);
if ((int)$st->fetchColumn() >= 6) { m_page('Even rustig aan', '<p>Er zijn te veel aanmeldingen vanaf dit adres. Probeer het over een uur opnieuw.</p>', 429, $terug); }
$db->prepare('INSERT INTO ratelimit (ip, ts) VALUES (?, ?)')->execute(['mel|' . $ip, time()]);
m_opruimen($db);

$st = $db->prepare('SELECT * FROM meldingen WHERE email = ? COLLATE NOCASE AND plaats = ? COLLATE NOCASE');
$st->execute([$email, $plaats]);
$r = $st->fetch();
if (!$r) {
    $token = bin2hex(random_bytes(16));
    $db->prepare('INSERT INTO meldingen (email, plaats, token, aangemeld_op, omgeving) VALUES (?, ?, ?, ?, ?)')->execute([$email, $plaats, $token, time(), $omgeving]);
    $r = ['id' => $db->lastInsertId(), 'token' => $token, 'bevestigd_op' => null, 'bevestigingsmail_op' => null, 'omgeving' => $omgeving];
} elseif (empty($r['bevestigd_op'])) {
    // nog niet bevestigd: de laatste keuze telt. Bij een bevestigd adres verandert een formulier niets (anders kan een ander zijn keuze wijzigen).
    $db->prepare('UPDATE meldingen SET omgeving = ? WHERE id = ?')->execute([$omgeving, $r['id']]);
    $r['omgeving'] = $omgeving;
}
// Steeds dezelfde uitkomst, ook bij een adres dat al bevestigd is (anders kan iemand nagaan wie er is aangemeld).
if (empty($r['bevestigd_op']) && (empty($r['bevestigingsmail_op']) || $r['bevestigingsmail_op'] < time() - 86400)) {
    $link = cfg()['base_url'] . '/melding.php?b=' . $r['token'];
    $tekst = m_tekst_bevestig($plaats, $link, !empty($r['omgeving']));
    if (send_mail($email, 'Bevestig je aanmelding voor nieuwe ansichtkaarten van ' . $plaats, $tekst, mail_html_van_tekst($tekst))) {
        $db->prepare('UPDATE meldingen SET bevestigingsmail_op = ? WHERE id = ?')->execute([time(), $r['id']]);
    }
}
m_page('Bijna klaar', '<p>Ik heb een mail gestuurd naar het adres dat je hebt opgegeven. Klik daarin op de link om je aanmelding te bevestigen. Zie je de mail niet, kijk dan ook in je spam.</p>', 200, $terug);
