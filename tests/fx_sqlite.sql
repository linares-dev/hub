PRAGMA foreign_keys=ON;
BEGIN TRANSACTION;
CREATE TABLE IF NOT EXISTS "autor" (id INTEGER PRIMARY KEY AUTOINCREMENT, nombre TEXT NOT NULL);
CREATE TABLE libro (id INTEGER PRIMARY KEY, titulo TEXT, autor_id INTEGER NOT NULL REFERENCES autor(id), editorial_id INTEGER, UNIQUE(titulo, autor_id));
CREATE TABLE [prestamo] (libro_id INT, socio_id INT, PRIMARY KEY (libro_id, socio_id), FOREIGN KEY(libro_id) REFERENCES libro(id));
INSERT INTO autor VALUES(1,'x;y');
COMMIT;
