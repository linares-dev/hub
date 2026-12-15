-- Código corto de emparejamiento (para escribirlo en la app anclada de iOS, que no comparte almacenamiento con Safari).
-- Las filas del mismo emparejamiento (código largo del QR + código corto) comparten grp: al canjear una, se invalida la otra.
ALTER TABLE inbox_pairings ADD COLUMN grp TEXT;
