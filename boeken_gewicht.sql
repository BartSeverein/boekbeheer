-- Gewicht per boek in gram, zonder verpakking (aangevuld door gewicht_aanvullen.py of ingevuld op Boekdetails).
-- NULL = nog niet opgezocht, 0 = opgezocht maar onbekend (wordt op het dashboard als "Onbekend" getoond).
ALTER TABLE books ADD COLUMN IF NOT EXISTS weight_g INTEGER;
-- TRUE als het gewicht is geschat uit pagina's en vorm (dashboard toont dan "(geschat)").
ALTER TABLE books ADD COLUMN IF NOT EXISTS weight_estimated BOOLEAN;
