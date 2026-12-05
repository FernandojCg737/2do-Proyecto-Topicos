"""Poblado inicial local de database/tienda.db si todavía no contiene datos.

Combina una muestra representativa de docs/datasets/dataset_3_inventario_ventas_amazon.xlsx
con la información operativa de la tienda y productos variados con tallas y stocks diversos,
para que la aplicación local y las demostraciones funcionen de inmediato sin Docker.
"""

from pathlib import Path
import json
import pandas as pd

from src.data.conexion import asegurar_tablas_campanas, tienda_cargada, transaccion
from src.data.inventario import importar_tablas

RAIZ_REPO = Path(__file__).resolve().parent.parent.parent.parent
DATASET_3 = RAIZ_REPO / "docs" / "datasets" / "dataset_3_inventario_ventas_amazon.xlsx"


def inicializar_base_local(forzar: bool = False) -> dict:
    """Importa datos iniciales en database/tienda.db si la base está vacía."""
    asegurar_tablas_campanas()
    if tienda_cargada() and not forzar:
        return {"seeded": False, "motivo": "La base de datos ya contiene productos."}

    hojas = []
    skus_importados = set()

    if DATASET_3.exists():
        df_prod = pd.read_excel(DATASET_3, sheet_name="productos")
        # Tomamos hasta 25 productos por categoría (hasta ~400) para mantener respuestas rápidas y variadas
        df_muestra = (
            df_prod.groupby("categoria", group_keys=False)
            .head(25)
            .loc[:, ["sku", "nombre", "categoria", "talla", "color", "precio", "stock"]]
            .copy()
        )
        # Normalizamos precios muy bajos (< 15 Bs) a valores textiles realistas para campañas
        df_muestra["precio"] = df_muestra["precio"].apply(lambda x: round(max(float(x), 45.0), 2))
        skus_importados = set(df_muestra["sku"].astype(str))
        hojas.append(("productos", df_muestra))

        df_ventas = pd.read_excel(DATASET_3, sheet_name="ventas")
        df_ventas_muestra = df_ventas[df_ventas["sku"].astype(str).isin(skus_importados)].head(600)
        if not df_ventas_muestra.empty:
            hojas.append(
                (
                    "ventas",
                    df_ventas_muestra.loc[:, ["fecha", "sku", "cantidad", "precio_unitario"]],
                )
            )

    # Productos boutique curados (garantiza abrigos, poleras, jeans, camisas con stock alto y bajo)
    boutique = pd.DataFrame(
        [
            {"sku": "ABR-001", "nombre": "Abrigo Trench Clásico Camel", "categoria": "abrigos", "talla": "M", "color": "camel", "precio": 890.0, "stock": 18},
            {"sku": "ABR-002", "nombre": "Abrigo Lana Invierno Negro", "categoria": "abrigos", "talla": "L", "color": "negro", "precio": 740.0, "stock": 22},
            {"sku": "ABR-003", "nombre": "Chaqueta Parka Impermeable", "categoria": "abrigos", "talla": "M", "color": "verde", "precio": 520.0, "stock": 14},
            {"sku": "ABR-004", "nombre": "Abrigo Oversize Gris", "categoria": "abrigos", "talla": "S", "color": "gris", "precio": 680.0, "stock": 3},
            {"sku": "POL-001", "nombre": "Polera Algodón Premium Blanca", "categoria": "poleras", "talla": "M", "color": "blanco", "precio": 120.0, "stock": 28},
            {"sku": "POL-002", "nombre": "Polera Básica Cuello Redondo", "categoria": "poleras", "talla": "L", "color": "negro", "precio": 95.0, "stock": 2},
            {"sku": "JEA-001", "nombre": "Jean Slim Fit Indigo", "categoria": "jeans", "talla": "32", "color": "azul", "precio": 340.0, "stock": 16},
            {"sku": "JEA-002", "nombre": "Jean Recto Clásico Negro", "categoria": "jeans", "talla": "34", "color": "negro", "precio": 320.0, "stock": 4},
            {"sku": "CAM-001", "nombre": "Camisa Lino Premium Blanca", "categoria": "camisas", "talla": "M", "color": "blanco", "precio": 290.0, "stock": 15},
            {"sku": "BUZ-001", "nombre": "Buzo Hoodie Urbano Gris", "categoria": "buzos", "talla": "L", "color": "gris", "precio": 260.0, "stock": 20},
        ]
    )
    hojas.append(("productos_boutique", boutique))

    tienda_df = pd.DataFrame(
        [
            {
                "nombre": "Aura Boutique",
                "direccion": "Av. San Martín #450, Equipetrol, Santa Cruz",
                "horarios": "Lunes a sábado de 09:30 a 20:30; domingos de 10:30 a 18:00.",
                "envios": "Envíos en el día dentro de Santa Cruz (Bs 20, gratis desde Bs 350). Envíos a todo Bolivia en 24-48 h.",
                "devoluciones": "Cambios y devoluciones dentro de los 15 días con boleta y prenda sin uso ni etiquetas removidas.",
                "metodos_pago": "QR bancario, tarjetas de débito/crédito, transferencia y efectivo en tienda.",
            }
        ]
    )
    hojas.append(("tienda", tienda_df))

    resumen = importar_tablas(hojas, reemplazar=forzar)
    return {"seeded": True, "resumen": resumen["hojas"]}


if __name__ == "__main__":
    print(json.dumps(inicializar_base_local(forzar=True), indent=2, ensure_ascii=False))
