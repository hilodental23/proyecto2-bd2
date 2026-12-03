## Cómo levantar el proyecto

### 1. Construir los contenedores

```
docker compose build


http://localhost:8888/?token=bd2
```

### 2. Etapa 1: ETL con Spark
Spark y Solr juntos no caben en 8 GB, así que durante esta etapa Solr debe estar apagado.

```
docker compose up -d jupyter

docker compose stop solr app
docker compose restart jupyter
```

1. Abrir `notebook/etl.ipynb` y ejecutar todas las celdas (Run All), seleccionar el kernel "Existing Jupyter Server".
2. Al terminar, el conjunto final queda en `data/clean/solr_docs/`.
3. Apagar el kernel del notebook para liberar la memoria de Spark.

### 3. Etapa 2: configurar Solr e indexar

```
docker compose up -d solr jupyter
```

1. Verificar que Solr esté activo en http://localhost:8983
2. Abrir `notebook/solr.ipynb` y ejecutar todas las celdas. 
   - desactiva la creación automática de campos,
   - define el esquema (tipos de campo, campo espacial con JTS y copyFields),
   - indexa los 3 276 323 documentos,
   - prueba las consultas de proximidad y de polígono.

### 4. Aplicación

```
docker compose up -d app
```

Abrir http://localhost:5000. En la parte superior debe aparecer "Documentos indexados en Solr: 3.276.323".

### 5. Apagar

```
docker compose down
```

## Puertos

| Servicio | Dirección |
|---|---|
| Jupyter | http://localhost:8888/?token=bd2 |
| Interfaz de Spark (mientras corre una sesión) | http://localhost:4040 |
| Solr | http://localhost:8983 |
| Aplicación | http://localhost:5000 |

## Tecnologías

- Apache Spark 4.3 (PySpark, Spark SQL, MLlib) en Jupyter.
- GeoPandas y Shapely (lectura del shapefile, conversión de coordenadas y prueba punto en polígono).
- scikit-learn (Isolation Forest).
- Apache Solr 9.8 con JTS 1.19.
- Python 3.12 con Flask y requests.
- HTML, CSS y JavaScript con Leaflet 1.9.4, Leaflet.draw 1.0.4 y Chart.js 4.4.1.
- Docker y Docker Compose.
