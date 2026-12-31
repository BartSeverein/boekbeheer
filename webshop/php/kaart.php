<?php
// De winkelwagen van severein.nl neemt kaarten over vanaf kaarten.severein.nl: ?n=260112_01,260112_02
// -> {ok, items:[{n, id, title, price_cents, ship_cents, max, img}], missing:[kaartnummers]}
// Prijs en voorraad komen uit de catalogus (niet uit de link), en max houdt rekening met betaalde en gereserveerde bestellingen.
require __DIR__ . '/lib.php';

$want = [];
foreach (explode(',', (string)($_GET['n'] ?? '')) as $n) {
    $n = trim($n);
    if (preg_match('/^((20)?\d{6}_\d{2,3}|\d{8})$/', $n)) { $want[$n] = true; }
}
$want = array_slice(array_keys($want), 0, 20);
if (!$want) { json_out(['ok' => false, 'error' => 'geen kaarten'], 400); }
if (!extension_loaded('pdo_sqlite') || !is_file(data_path('catalog.sqlite'))) { json_out(['ok' => false, 'error' => 'unavailable'], 503); }
try {
    $cat = db_catalog();
    $ph = implode(',', array_fill(0, count($want), '?'));
    $st = $cat->prepare("SELECT id, kaartnummer, title, price_cents, ship_cents, img FROM cards WHERE kaartnummer IN ($ph)");
    $st->execute($want);
    $rows = $st->fetchAll();
    $av = available_map(array_map(function ($r) { return (int)$r['id']; }, $rows));
    $items = []; $found = [];
    foreach ($rows as $r) {
        $max = (int)($av[(int)$r['id']] ?? 0);
        $found[$r['kaartnummer']] = true;
        if ($max < 1) { continue; }
        $items[] = ['n' => $r['kaartnummer'], 'id' => (int)$r['id'], 'title' => $r['title'], 'price_cents' => (int)$r['price_cents'],
                    'ship_cents' => (int)$r['ship_cents'], 'max' => $max, 'img' => (string)$r['img']];
    }
    $have = array_map(function ($i) { return $i['n']; }, $items);
    json_out(['ok' => true, 'items' => $items, 'missing' => array_values(array_diff($want, $have))]);
} catch (Throwable $e) {
    error_log('kaart.php: ' . $e->getMessage());
    json_out(['ok' => false, 'error' => 'failed'], 500);
}
