-- Esquema de ejemplo (tienda online) para probar la vista «Esquema SQL». Contiene fallos a propósito.
CREATE TABLE `clientes` (
  `id` int unsigned NOT NULL AUTO_INCREMENT,
  `nombre` varchar(120) NOT NULL,
  `email` varchar(190) NOT NULL,
  `password` varchar(20) DEFAULT NULL,
  `creado` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_email` (`email`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Clientes registrados';

CREATE TABLE `categorias` (
  `id` int unsigned NOT NULL AUTO_INCREMENT,
  `nombre` varchar(80) NOT NULL,
  `padre_id` int unsigned DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_padre` (`padre_id`),
  CONSTRAINT `fk_cat_padre` FOREIGN KEY (`padre_id`) REFERENCES `categorias` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE `proveedores` (
  `id` int unsigned NOT NULL AUTO_INCREMENT,
  `nombre` varchar(120) NOT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB;

CREATE TABLE `productos` (
  `id` int unsigned NOT NULL AUTO_INCREMENT,
  `categoria_id` int unsigned NOT NULL,
  `nombre` varchar(160) NOT NULL,
  `precio` float NOT NULL,
  `stock` int NOT NULL DEFAULT 0,
  `proveedor_id` int unsigned DEFAULT NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT `fk_prod_cat` FOREIGN KEY (`categoria_id`) REFERENCES `categorias` (`id`)
) ENGINE=InnoDB;

CREATE TABLE `pedidos` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `cliente_id` int unsigned NOT NULL,
  `estado` enum('nuevo','pagado','enviado') NOT NULL DEFAULT 'nuevo',
  `total` decimal(10,2) NOT NULL,
  `fecha` datetime NOT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_cli` (`cliente_id`),
  CONSTRAINT `fk_ped_cli` FOREIGN KEY (`cliente_id`) REFERENCES `clientes` (`id`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE `lineas_pedido` (
  `pedido_id` bigint unsigned NOT NULL,
  `producto_id` int unsigned NOT NULL,
  `cantidad` int NOT NULL DEFAULT 1,
  `precio_unit` decimal(10,2) NOT NULL,
  PRIMARY KEY (`pedido_id`,`producto_id`),
  CONSTRAINT `fk_lin_ped` FOREIGN KEY (`pedido_id`) REFERENCES `pedidos` (`id`) ON DELETE CASCADE,
  CONSTRAINT `fk_lin_prod` FOREIGN KEY (`producto_id`) REFERENCES `productos` (`id`)
) ENGINE=InnoDB;

CREATE TABLE `resenas` (
  `id` int NOT NULL AUTO_INCREMENT,
  `producto_id` int unsigned NOT NULL,
  `cliente_id` int unsigned NOT NULL,
  `texto` text,
  `valoracion` tinyint NOT NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT `fk_res_prod` FOREIGN KEY (`producto_id`) REFERENCES `productos` (`id`),
  CONSTRAINT `fk_res_cli` FOREIGN KEY (`cliente_id`) REFERENCES `clientes` (`id`)
) ENGINE=InnoDB;

CREATE TABLE `log_visitas` (
  `ip` varchar(45) NOT NULL,
  `url` varchar(255) NOT NULL,
  `visto` datetime NOT NULL
) ENGINE=MyISAM;

CREATE TABLE `cupones` (
  `codigo` varchar(20) NOT NULL,
  `pedido_id` bigint unsigned DEFAULT NULL,
  `descuento` double NOT NULL,
  PRIMARY KEY (`codigo`),
  CONSTRAINT `fk_cup_ped` FOREIGN KEY (`pedido_id`) REFERENCES `pedidos` (`id`),
  CONSTRAINT `fk_cup_camp` FOREIGN KEY (`campana`) REFERENCES `campanas` (`id`)
) ENGINE=InnoDB;

INSERT INTO `clientes` (`nombre`,`email`) VALUES ('Ana; "la jefa"','ana@example.com'),('O''Brien','ob@example.com');
INSERT INTO `productos` VALUES (1,1,'Cable HDMI \'2m\'',9.5,10,NULL);
DROP TABLE IF EXISTS `viejo`;
