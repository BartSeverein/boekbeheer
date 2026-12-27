"""
kaarten_site.py — proefpagina voor de ansichtkaartenshop (kaarten.severein.nl) bouwen en via SFTP in de eigen webroot zetten.

Gebruik:  python kaarten_site.py [ja] [overschrijven]
  zonder 'ja'  : proefrun, er wordt niets geüpload
  'overschrijven': mag een bestaand bestand op de server vervangen dat wij niet zelf hebben geplaatst (bijv. een lege index.html van de hoster)

Veiligheid: de map op de server komt UITSLUITEND uit KAARTEN_SFTP_ROOT (bijvoorbeeld /var/www/kaarten.severeinservices.nl).
Is die niet ingesteld, dan stopt het script, zodat er nooit per ongeluk in de webroot van de boekenshop wordt geschreven.
De inloggegevens zijn die van de boekenshop (WEBSHOP_SFTP_HOST/USER/PASS/KEY).
"""
import os
import sys
import tempfile
from pathlib import Path

GROEN = "#6fc16f"

PAGINA = """<!doctype html>
<html lang="nl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Oude ansichtkaarten | Severein</title>
<style>
body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#222;background:#f6faf6}
header{background:%(groen)s;color:#fff;padding:2.2rem 1.2rem;text-align:center}
header h1{margin:0;font-size:2rem}
main{max-width:40rem;margin:2rem auto;padding:0 1.2rem;line-height:1.6;text-align:center}
a{color:#2f7d32}
</style>
</head>
<body>
<header><h1>Oude ansichtkaarten</h1></header>
<main>
<p>Hier komt binnenkort een winkel met oude ansichtkaarten: stads- en dorpsgezichten, klederdracht en nog veel meer, elk met voor- en achterkant.</p>
<p>Zoek je boeken? Kijk dan bij <a href="https://severein.nl/">severein.nl</a>.</p>
</main>
</body>
</html>
""" % {"groen": GROEN}


def main(argv):
    execute = len(argv) > 1 and argv[1].lower() in ("ja", "yes", "true", "1")
    overwrite = "overschrijven" in [a.lower() for a in argv[2:]]
    root = (os.environ.get("KAARTEN_SFTP_ROOT") or "").strip()
    if not root:
        print("KAARTEN_SFTP_ROOT ontbreekt (verwacht: /var/www/kaarten.severeinservices.nl). Gestopt, er is niets gedaan.")
        return 2
    os.environ["WEBSHOP_SFTP_ROOT"] = root   # connect_from_env leest deze

    out = Path(tempfile.mkdtemp(prefix="kaarten_dist_"))
    (out / "index.html").write_text(PAGINA, encoding="utf-8")
    (out / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    print(f"Gebouwd: {len(list(out.iterdir()))} bestanden. Doelmap op de server: {root}")

    from webshop.deploy import connect_from_env, deploy
    remote = connect_from_env()
    result = deploy(remote, out, mode="full", execute=execute, allow_overwrite=overwrite, log=print)
    print(result)
    if not execute:
        print("PROEFRUN: er is niets geüpload. Start opnieuw met echt_uitvoeren = ja.")
    return 0 if not (execute and result.get("failed")) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
