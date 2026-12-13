--
-- PostgreSQL database dump
--
SET statement_timeout = 0;
CREATE SCHEMA app;
CREATE TYPE app.estado AS ENUM ('a','b');
CREATE FUNCTION app.f() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN CREATE TABLE fake (id int); RETURN NEW; END; $$;
CREATE TABLE app.usuarios (
    id integer NOT NULL,
    email character varying(255) NOT NULL,
    perfil_id bigint,
    creado timestamp with time zone DEFAULT now() NOT NULL,
    tags text[]
);
CREATE TABLE app.perfiles (
    id bigserial PRIMARY KEY,
    bio text,
    precio numeric(10,2),
    usuario_id integer UNIQUE REFERENCES app.usuarios(id) ON DELETE CASCADE
);
CREATE TABLE public.mensajes (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    usuario_id integer,
    texto text,
    CONSTRAINT mensajes_pkey PRIMARY KEY (id)
);
COPY app.usuarios (id, email) FROM stdin;
1	a@b.c
2	'; DROP TABLE x; --
\.
ALTER TABLE ONLY app.usuarios ADD CONSTRAINT usuarios_pkey PRIMARY KEY (id);
ALTER TABLE ONLY app.usuarios ADD CONSTRAINT usuarios_perfil_fk FOREIGN KEY (perfil_id) REFERENCES app.perfiles(id);
ALTER TABLE ONLY public.mensajes ADD CONSTRAINT m_fk FOREIGN KEY (usuario_id) REFERENCES app.usuarios(id) ON DELETE SET NULL;
CREATE UNIQUE INDEX idx_email ON app.usuarios USING btree (email);
CREATE INDEX idx_m ON public.mensajes (usuario_id);
CREATE VIEW app.v AS SELECT 1;
