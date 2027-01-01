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

function m_tekst_bevestig($plaats, $link) {
    $n = cfg()['name'];
    return "Hallo,\n\nJij (of iemand anders) heeft dit e-mailadres opgegeven om een bericht te ontvangen zodra er nieuwe oude ansichtkaarten van "
        . $plaats . " te koop staan op " . preg_replace('#^https?://#', '', m_cards_base()) . ".\n\nKlik op deze link om je aanmelding te bevestigen:\n" . $link
        . "\n\nHeb je je niet aangemeld? Negeer deze mail dan. Er gebeurt niets en je e-mailadres wordt na 14 dagen gewist.\n\nGroet,\n" . $n . "\n";
}

function m_tekst_nieuw($plaats, $kaarten, $totaal, $plaats_url, $afmeld) {
    $n = cfg()['name'];
    $een = $totaal === 1;
    $t = "Hallo,\n\nEr " . ($een ? "is een nieuwe oude ansichtkaart" : "zijn " . $totaal . " nieuwe oude ansichtkaarten") . " van " . $plaats . " te koop:\n\n";
    foreach ($kaarten as $k) {
        $t .= "- " . $k['titel'] . ", € " . number_format((float)$k['prijs'], 2, ',', '.') . "\n  " . $k['url'] . "\n";
    }
    if ($totaal > count($kaarten)) { $t .= "\n... en nog " . ($totaal - count($kaarten)) . " kaarten. Alle kaarten van " . $plaats . ":\n" . $plaats_url . "\n"; }
    $t .= "\nGroet,\n" . $n . "\n\n--\nJe ontvangt deze mail omdat je je hebt aangemeld voor nieuwe ansichtkaarten van " . $plaats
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
        m_page('Aanmelding bevestigd', '<p>Bedankt! Zodra er nieuwe oude ansichtkaarten van ' . htmlspecialchars($r['plaats'], ENT_QUOTES, 'UTF-8') . ' bijkomen, krijg je een mail. Onderaan elke mail staat een link om je weer af te melden.</p>');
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
    $nieuw = json_decode((string)($_POST['nieuw'] ?? '[]'), true);
    if (!is_array($nieuw)) { echo '{"ok":false,"error":"json"}'; exit; }
    $verzonden = 0; $mislukt = 0; $wacht = 0; $max = 300; $tussenruimte = 7 * 86400;
    foreach ($nieuw as $groep) {
        $plaats = trim((string)($groep['plaats'] ?? '')); $alle = (array)($groep['kaarten'] ?? []);
        if ($plaats === '' || !$alle) { continue; }
        $plaats_url = (string)($groep['url'] ?? m_cards_base());
        $st = $db->prepare('SELECT * FROM meldingen WHERE plaats = ? COLLATE NOCASE AND bevestigd_op IS NOT NULL');
        $st->execute([$plaats]);
        foreach ($st->fetchAll() as $r) {
            // Wat is nieuw voor deze persoon: kaarten die voor het eerst zijn doorgegeven na zijn vorige mail (of na zijn bevestiging).
            $vanaf = max((int)$r['laatste_mail'], (int)$r['bevestigd_op']);
            $kaarten = array_values(array_filter($alle, function ($k) use ($vanaf) { return (int)($k['sinds'] ?? 0) > $vanaf; }));
            if (!$kaarten) { continue; }
            if ($r['laatste_mail'] && time() - (int)$r['laatste_mail'] < $tussenruimte) { $wacht++; continue; }
            if ($verzonden + $mislukt >= $max) { break 2; }
            $totaal = count($kaarten); $getoond = array_slice($kaarten, 0, 25);
            $afmeld = cfg()['base_url'] . '/melding.php?s=' . $r['token'];
            $onderwerp = $totaal === 1 ? 'Nieuwe ansichtkaart van ' . $plaats : 'Nieuwe ansichtkaarten van ' . $plaats;
            if (send_mail($r['email'], $onderwerp, m_tekst_nieuw($plaats, $getoond, $totaal, $plaats_url, $afmeld))) {
                $verzonden++;
                $db->prepare('UPDATE meldingen SET laatste_mail = ? WHERE id = ?')->execute([time(), $r['id']]);
            } else { $mislukt++; }
        }
    }
    echo json_encode(['ok' => true, 'verzonden' => $verzonden, 'mislukt' => $mislukt, 'wacht' => $wacht, 'max' => $max]);
    exit;
}

// --- aanmelden (formulier)
$plaats = trim(preg_replace('/\s+/', ' ', (string)($_POST['plaats'] ?? '')));
$email = trim((string)($_POST['email'] ?? ''));
$terug = m_terug($_POST['terug'] ?? '/');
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
    $db->prepare('INSERT INTO meldingen (email, plaats, token, aangemeld_op) VALUES (?, ?, ?, ?)')->execute([$email, $plaats, $token, time()]);
    $r = ['id' => $db->lastInsertId(), 'token' => $token, 'bevestigd_op' => null, 'bevestigingsmail_op' => null];
}
// Steeds dezelfde uitkomst, ook bij een adres dat al bevestigd is (anders kan iemand nagaan wie er is aangemeld).
if (empty($r['bevestigd_op']) && (empty($r['bevestigingsmail_op']) || $r['bevestigingsmail_op'] < time() - 86400)) {
    $link = cfg()['base_url'] . '/melding.php?b=' . $r['token'];
    if (send_mail($email, 'Bevestig je aanmelding voor nieuwe ansichtkaarten van ' . $plaats, m_tekst_bevestig($plaats, $link))) {
        $db->prepare('UPDATE meldingen SET bevestigingsmail_op = ? WHERE id = ?')->execute([time(), $r['id']]);
    }
}
m_page('Bijna klaar', '<p>Ik heb een mail gestuurd naar het adres dat je hebt opgegeven. Klik daarin op de link om je aanmelding te bevestigen. Zie je de mail niet, kijk dan ook in je spam.</p>', 200, $terug);
