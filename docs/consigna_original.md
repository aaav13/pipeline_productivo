# Consigna original

Texto de la cátedra (Alejandro Bolaños, Zulip, canal #Pipeline › Consigna). Copiado textual.

---

## Nueva modalidad de entrega para los lunes: pipeline productivo

### Por qué cambiamos

Varias veces hablamos en clase de lo mismo: ajustar un modelo lleva cada vez menos tiempo, y lo que gana peso es ponerlo rápido en producción y mejorarlo con en el ongoing. Lo importante es que el modelo funcione bien dentro de un ecosistema. Tiene que estar monitoreado y controlado, tiene que mostrar sus resultados con claridad a las áreas de negocio y, además, tiene que dejarlos a ustedes dormir tranquilos.

Por eso la cátedra de los lunes decidió cambiar el enfoque para la última parte del año. Hay dos razones:

- **Ampliar su perfil profesional.** La industria está cambiando: escribir código es cada vez más rápido, y por eso el rol abarca cada vez más responsabilidades.
- **Conocer un desarrollo de punta a punta.** Esto incluye trabajar con las limitaciones de entorno que, con distintos matices, aparecen en cualquier organización.

### Objetivo

Pasamos de una entrega centrada en un submit a construir un pipeline productivo. El pipeline procesa los datos mes a mes y genera dos cosas: los scores que usa marketing y los reportes de control y evolución de los modelos. Es mucho más parecido a lo que se hace en una organización real.

Lo central ya no es solo maximizar la ganancia de un mes, sino tener un pipeline que funcione en condiciones parecidas a las de un entorno real. La ganancia sigue importando, pero no es lo único que se evalúa.

### Consigna técnica

**Datos de entrenamiento.** Las estrategias y los modelos tienen que definirse únicamente con datos del período 201901–201912. Tengan en cuenta que 201912 no tiene target.

Se puede reentrenar dentro del pipeline mes a mes, siempre que se respete el límite de tiempo.

**Input.** El pipeline toma un archivo mensual desde la carpeta `input/`:

- Nombre: `<yyyymm>.csv`
- Separador: `,`
- Con encabezado
- Obviamente, sin clase alguna

Cada archivo se procesa una sola vez.

La ejecución se puede iniciar a mano.

Cada pipeline tiene que correr al menos dos modelos o estrategias, pero entrega una sola recomendación por cliente. Los demás modelos funcionan como alternativas y su desempeño se compara en el reporte.

**Tiempo máximo:** 15 minutos por mes, desde que se copia el archivo en `input/` hasta que están el archivo de salida y el reporte actualizado.

**Archivo de salida.** Va en la carpeta `output/`:

- Nombre: `churn_<yyyymm>.csv`
- Separador: `,`
- Con encabezado
- Campos obligatorios: `numero_de_cliente`, `probabilidad` y `enviar` (1 o 0)
- Campos opcionales: cualquier dato que le sume valor comercial a la campaña.

**Reporte de seguimiento.** Es un reporte acumulativo que se actualiza con cada mes procesado y muestra cómo evoluciona el modelo en "producción".

**Stack tecnológico.** Lo eligen ustedes. En las próximas clases vamos a ver distintos frameworks y enfoques, y en el material de la clase de MLOps hay varias opciones. Un script, o una secuencia de scripts, es una excelente elección.

### Antes de la clase

- Llegar con el entorno configurado y probado. Recomendamos usar la nube con entornos estándar para evitar problemas de último momento. También se puede usar una notebook personal, siempre que cumpla el límite de tiempo sin resignar la calidad de los modelos.
- Dejar el sistema funcionando y probado con la secuencia completa de 202001 a 202006.
- Compartir el repositorio de GitHub con un README claro y conciso [A DEFINIR: fecha límite y usuarios con acceso].

### Durante la clase

- La cátedra entrega archivos equivalentes a 202007, 202008 y 202009.
- Junto con su tutor, van a copiar los archivos de a uno en `input/` y a procesar cada mes de principio a fin.
- Mientras corre, vamos a revisar el código, mirar los reportes y preguntarles por las decisiones de arquitectura.
- Puede haber mates para acompañar el proceso.

### Criterios de evaluación

El 40% de la nota de la segunda competencia se distribuirá en los 4 criterios:

- **Calidad de los scores.** Qué tan buenos y qué tan estables son. Vamos a mirar las curvas de ganancia y las recomendaciones. No hay una competencia directa entre grupos, pero el desempeño sigue siendo importante.
- **Exploración.** La originalidad de las estrategias, más allá de su puntaje. Valoramos que se alejen de la receta estándar del baseline y que puedan justificar por qué.
- **Medición.** La calidad del reporte y de sus métricas. Lo estético no importa: un Excel puede tener la nota máxima. Lo que importa es qué busca informar y cómo lo informa.
- **Industrialización.** La calidad del proceso: qué tan claro es y qué tan fácil es reemplazar una parte o escalarlo. No hace falta Kubernetes ni nada complejo. Sí hace falta que todo el equipo entienda el pipeline y pueda operarlo, sin depender de una sola persona.

Puede un item sobresalir y compensar otro que este más flojo.
