# Hallazgos medidos

Lo que probamos, con qué números, y qué salió mal. Todo lo de acá está medido
sobre el dataset de la competencia 02, no es criterio ni intuición. Los scripts
que producen cada tabla están en `tools/` y se nombran en cada sección.

> ## ⚠️ Advertencia: qué de esto está contaminado
>
> La consigna dice, textual: *"Las estrategias y los modelos tienen que definirse
> únicamente con datos del período 201901–201912"*. **Los experimentos de las
> secciones 3, 4 y 5 puntuaron meses de 2020**, que es justamente lo que el
> pipeline procesa como producción. Es una violación de esa restricción y hay que
> leer el documento sabiéndolo.
>
> | conclusión | ¿se sostiene? |
> |---|---|
> | El corte es `P(BAJA+2) > 2,5%` | **Sí, entera.** Sale de dividir `27.500 / 1.100.000`, dos números de la consigna. No se ajustó contra ningún dato. |
> | Reentrenar cada mes | **La decisión sí, la evidencia no.** La consigna permite explícitamente reentrenar dentro del pipeline; pero el número que la respalda (el acantilado de 202006) salió de mirar 2020. |
> | Descartar la calibración isotónica | **No.** Es 100% de 2020. Hay que rehacerla. |
> | Desinflar el undersampling | **Sí.** Es aritmética de probabilidades, verificado con datos simulados, sin tocar el dataset. |
>
> **Qué hay que hacer:** rehacer las secciones 3, 4 y 5 puntuando solo meses de
> 2019. Se pueden puntuar 201906 a 201910 con todo el entrenamiento adentro del
> período permitido. Es la Fase 3 del plan, **en curso**: el banco de pruebas
> limpio es `tools/lab2019.py` y la sección 11 ya está hecha enteramente dentro
> de 2019.
>
> **Un límite que no era obvio y conviene saber:** la etiqueta de 201911 necesita
> 202001 y la de 201912 necesita 202002, porque BAJA+2 se deduce de la presencia
> dos meses después. O sea que esos dos meses están contaminados **aunque el mes
> sea de 2019**, y el parquet de features los trae etiquetados igual porque se
> armó con el panel completo. El último mes con etiqueta legítima es **201910**.
> `lab2019.verificar()` corta la corrida si un experimento los pide.
>
> Se deja escrito en vez de corregirlo en silencio porque el jueves nos pueden
> preguntar de dónde salió cada número, y porque un resultado que no se puede
> defender es peor que no tenerlo.

Las cifras de ganancia usan **1.072.500 por acierto BAJA+2 y 27.500 por estímulo
errado**, que son las de esta competencia. Ojo: `src/config.py` todavía tiene las
de la competencia 01 (780.000 / 20.000) — ver "Pendientes".

---

## 0. La disciplina que nos impusimos

Tres reglas, porque sin ellas los números mienten:

1. **Honestidad temporal.** La clase de un mes X se conoce recién cuando llega
   X+2 (BAJA+2 = está en X, está en X+1, no está en X+2). Parado en el mes M, lo
   último etiquetado que existe es **M-2**. Ningún experimento usa como
   validación un mes que el operador real no tendría sobre la mesa ese día.
2. **Un control dentro de cada experimento.** Una configuración donde dos brazos
   tienen que dar idéntico por construcción. Si no dan idéntico, hay un bug.
   Esto nos ahorró publicar dos conclusiones falsas (ver 3 y 4).
3. **2020 se mira lo menos posible.** Medir la degradación *era* el experimento,
   así que lo gastamos; pero el tuneo de hiperparámetros se va a hacer puntuando
   meses de 2019 nada más (ver "Pendientes").

---

## 1. Los datos: la clase y el agujero de 2020

`tools/armar_panel.py` construye el panel 201901–202006 desde el crudo de la
cátedra, derivando `clase_ternaria` con dos LEFT JOIN a M+1 y M+2.

**Verificación:** los doce meses de 2019 coinciden **exactamente** con
`datos_2019.parquet` de la cátedra, en BAJA+1 y en BAJA+2. La derivación es
correcta, no hay que creerme.

**BAJA+2 por mes:**

| | 2019 (rango) | 202001 | 202002 | 202003 | 202004 | 202005 | 202006 |
|---|---|---|---|---|---|---|---|
| BAJA+2 | 543–791 | 521 | **213** | 398 | 524 | 566 | 610 |

202002 tiene **213 bajas contra un piso de 543 en 2019**. No es ruido: BAJA+2 en
febrero significa que el cliente desapareció en abril de 2020, y la Comunicación
A 6942 del BCRA cerró las sucursales al público del 20 al 31 de marzo, prorrogado
al 12 de abril. La gente no pudo irse porque no pudo entrar.

Esto importa para el pipeline: **un mes puede estar deprimido por causas que no
están en los datos**, y ningún criterio de corte lo arregla (ver 4).

---

## 2. Un bug de lags que estaba cambiando los números

`src/fe.py`. Los lags calculados con `groupby().shift(k)` son **posicionales**:
si a un cliente le falta un mes, `shift(1)` trae el mes anterior *presente*, no
el mes anterior *del calendario*. Un cliente sin 202002 recibía en 202003 el
valor de 202001 como si fuera de febrero, y un `delta` inventado.

El arreglo es armar la grilla completa cliente × mes antes de shiftear, para que
un mes faltante produzca `NaN` y no un dato de otro mes.

`tools/prueba_lags.py` lo demuestra: el cliente al que le falta 202002 ahora
recibe `lag1 = NaN` en 202003 (antes recibía `10.0` y `delta1 = 20`). Pasa con
pandas 2.3.3 y con 3.1.2.

**Costo de las features:** **1.280 variables de modelo** (1.284 columnas, de las que
4 son claves) derivadas de 154 columnas base. Construir el panel entero de 18 meses
tarda 66 segundos y toca un pico de **48,5 GB** en una VM de 60 GB. El pipeline no
hace eso: usa una ventana de 9 meses y tarda **38 segundos**.

---

## 3. ¿Reentrenar sirve? (`tools/ventana_corrida.py`, `tools/corte_probabilidad.py`)

Dos esquemas, mes a mes:

- **A estático:** un solo modelo, entrenado en 201907–201909, nunca se toca.
- **B reentrena:** en el mes M entrena con `[M-5, M-4, M-3]`.

En M = 201912 los dos coinciden por construcción: **ese es el control.**

### El control encontró un bug y después pasó exacto

En la primera corrida los dos brazos **no** dieron idéntico: corte 3740 contra
5779. La causa era el sorteo del undersampling, que usaba `rng.random(len(df))`
y por lo tanto caía sobre filas distintas según cuántos meses se hubieran
cargado. Misma receta, distinto 20% de negativos.

El accidente midió algo útil: cambiando **solo** qué negativos entraban, la
ganancia se movió menos del 1% pero el "k óptimo" se movió **un 55%**. *El corte
elegido en un solo mes de validación es ruido.*

Arreglado (el sorteo ahora está atado al par `cliente, mes`), el control da
**diferencia máxima 0,00e+00**. Las comparaciones de acá en adelante son limpias.

### El estático no se degrada de a poco: se cae de un acantilado

Techo de ganancia por mes, en millones. El "techo" es lo que el modelo habría
ganado con el corte perfecto de ese mes: mide la **calidad del ordenamiento**,
sin el ruido de elegir el corte.

| mes | A estático | B reentrena | |
|---|---|---|---|
| 201912 | 300,9 | 300,9 | control |
| 202001 | 254,6 | 252,4 | −1% |
| 202002 | 57,6 | 58,3 | +1% |
| 202003 | 146,7 | 149,2 | +2% |
| 202004 | 164,4 | 173,9 | +6% |
| 202005 | 227,0 | 213,6 | −6% |
| 202006 | **75,0** | **204,6** | **+173%** |
| **total** | **1.226** | **1.353** | **+10%** |

Seis meses de empate y después 2,7 veces. **Todo el +10% del total es 202006.**
Un modelo entrenado en 2019 aguanta unos siete meses y después se desarma.

Esa es la respuesta medida a "cada cuánto reentrenar", y es un argumento mejor
que "porque los datos cambian".

---

## 4. ¿El corte se tunea o se deduce? (`tools/corte_probabilidad.py`)

La consigna fija el punto de equilibrio: estimular paga mientras
`P(BAJA+2) > 27.500 / 1.100.000 = 2,5%`. No hay nada que elegir ni que validar.

Para usar ese umbral el modelo tiene que devolver una probabilidad honesta, y el
de la sección 3 no la devolvía, por dos razones:

1. su objetivo era *BAJA+1 o BAJA+2 juntas* (BAJA+1 con peso 0,5), y **BAJA+1 no
   paga nada**: económicamente es un negativo;
2. el undersampling tira el 80% de los negativos, lo que **infla las
   probabilidades unas 5 veces** (verificado: tasa real 0,400% → muestra 1,973%).

Así que acá el objetivo es BAJA+2 contra todo lo demás, sin pesos, y la
probabilidad se desinfla analíticamente: `odds_real = s · odds_muestra` con
s = 0,2. Verificado: devuelve 0,00401 contra 0,00400 real.

### Resultado

Totales de los 7 meses, en millones:

| esquema | umbral 2,5% | top-k tuneado | techo |
|---|---|---|---|
| A estático | **577** | 1.168 | 1.226 |
| B reentrena | **1.253** | 1.235 | 1.353 |

Dos lecturas, una buena y una importante:

**El umbral empata con el top-k, sin tener nada que elegir.** 1.253 contra 1.235
es un +1,5%, que con 3 semillas es un empate, no una victoria. Pero empata *sin
mes de validación*: ese mes se puede meter en el entrenamiento y hay un paso
menos donde equivocarse.

**Sobre el modelo estático el umbral revienta.** En 202006 manda **39.386
clientes** en vez de ~4.800 y pierde 530 millones. La causa es calibración:
promete 5,4% y la realidad es 1,3%. El reentrenado en el mismo mes promete 5,1% y
cumple 5,5%.

Y acá está el punto que no es obvio: **el top-k esconde esa podredumbre y el
umbral la desnuda.** En 202006 el top-k del estático saca el 96% de su techo y
parece perfectamente sano, porque usa solo el *orden*, y el orden sobrevive
aunque los números estén inflados. El umbral mira el número, y el número ya es
mentira.

> **Deducir el corte y reentrenar no son dos decisiones independientes, son un
> paquete.** Con el corte deducido y sin reentrenar, un día cualquiera mandás 39
> mil estímulos. Con el top-k podés arrastrar un modelo podrido meses sin
> enterarte.

### Lo que falló: 202002 no se arregla con el corte

Esperábamos que el umbral se encogiera solo en un mes deprimido. **No pasó:**
mandó 4.436 clientes cuando el óptimo era 1.466, casi lo mismo que en un mes
normal, y sacó el 40% del techo.

La razón es que el modelo no ve el shock: las variables de febrero no dicen "en
abril cierran los bancos". **202002 no es un problema de corte, es un agujero.**

---

## 5. Resultado negativo: la calibración empeora todo (`tools/calibrar.py`)

Si recalibrar barato reemplazara reentrenar caro, el pipeline sería mucho más
simple. Probamos cinco variantes con isotónica, todas cortando en 2,5%.

Totales de 7 meses, en millones:

| cómo se decide el corte | total | % de su techo |
|---|---|---|
| B reentrena + corrección analítica | **1.253** | 93% |
| B reentrena + top-k tuneado | 1.235 | 91% |
| A estático + top-k tuneado | 1.168 | 95% |
| B reentrena + isotónica mensual | 844 | 62% |
| A estático + isotónica fija (201910) | 764 | 62% |
| A estático + corrección analítica | 577 | 47% |
| A estático + isotónica mensual | **380** | **31%** |

**La isotónica empeora todo, y reajustarla cada mes es la peor de las siete.**

El mecanismo: la curva se ajusta en M-2 y se aplica en M, lo que supone que la
relación entre lo que el modelo puntúa y cuánta gente se va de verdad se mantiene
estable dos meses. No se mantiene — *y esa inestabilidad es exactamente lo que
queríamos arreglar*. El arreglo depende de que el problema no exista.

Se ve en dos meses:

- **202004:** la curva se ajustó en 202002, el mes del derrumbe. Aplasta todo
  hacia abajo, así que casi nadie pasa el 2,5%: manda **1.414 clientes**.
- **202006:** la curva ajustada en 202004 empuja para arriba: manda **44.306** y
  pierde 647 millones, peor que sin calibrar.

La isotónica no corrige la deriva: **trasplanta el nivel de riesgo de un mes al
otro.** En 202006 el modelo recalibrado sigue prometiendo 3,7% y cumpliendo 1,2%.
Ni siquiera logró calibrar.

Detalle que vale la pena contar: **una corrección analítica de un solo parámetro,
deducida de la teoría, le gana a un ajuste no paramétrico flexible.** La
isotónica tiene toda la libertad del mundo para ajustarse… al mes equivocado.

**Conclusión general:** lo único estable mes a mes es el **orden**; el nivel
absoluto de riesgo no lo es. Todo criterio que dependa del nivel hereda esa
inestabilidad. El umbral de 2,5% funciona en B no porque sea robusto, sino porque
reentrenar mantiene el nivel fresco.

---

## 6. Configuración recomendada

| decisión | valor | evidencia |
|---|---|---|
| Ventana de entrenamiento | los 3 últimos meses **etiquetados** (`M-5, M-4, M-3`) | sección 3 |
| Cadencia de reentrenamiento | cada mes | sección 3: el acantilado a los 7 meses |
| Objetivo | BAJA+2 contra el resto, sin pesos | sección 4 (pero ver "abierto") |
| Undersampling de negativos | 0,2, con desinflado analítico | sección 4 |
| Corte | `P(BAJA+2) > 2,5%`, deducido | sección 4 |
| Calibración extra | **ninguna** | sección 5 |
| Ensamble | promedio de semillas | 3 semillas en los experimentos; subir a 20 |

Total medido con esta configuración: **1.253 millones** sobre 7 meses, 93% del
techo alcanzable.

---

## 7. Lo que queda abierto

**Objetivo: ¿BAJA+2 solo, o BAJA+1 como medio positivo?** Los dos experimentos
usaron objetivos distintos, así que sus techos no son comparables punto a punto,
pero la señal va en contra de lo que elegimos: con BAJA+1 como medio positivo el
techo de A fue **1.314** y el de B **1.377**, contra 1.226 y 1.353 con el
objetivo limpio. En 202006 la diferencia para A es grande (128 contra 75). O sea
que BAJA+1 parece aportar señal útil. Hay un trade-off real: el objetivo limpio
es el que habilita el umbral deducido. **Falta un experimento controlado** — los
números de BAJA+1 vienen de la corrida que tenía el bug del sorteo.

**El orden de lo que falta, y por qué ese orden:**

1. **Curva de rondas.** Las 500 rondas están puestas a dedo, sin early stopping.
   Se entrena una vez y se evalúa la ganancia a 100, 200, … 1500 rondas con
   `num_iteration` sobre el mismo modelo: un solo ajuste da toda la curva. Es lo
   más barato y puede valer más que todo lo demás.
2. **Canaritos / null importance.** 1.280 variables con `feature_fraction 0.5`:
   cada árbol mira ~640 columnas. Si la mitad es ruido, el modelo gasta la mitad
   de su presupuesto en ruido.
3. **Optuna, al final.** Puntuando la **ganancia sobre ventana corrida**, no el
   AUC de un mes: ya demostramos que elegir *un* número en *un* mes es ruido, y
   Optuna elige ocho a la vez. Y puntuando **meses de 2019 solamente** (201906 a
   201912 son usables con todo el entrenamiento dentro de 2019), para no gastar
   más el holdout. Correrlo antes de 1 y 2 es tunear para un espacio de variables
   que después vamos a cambiar.

---

## 8. Pendientes operativos

- **`src/config.py` tiene las constantes de la competencia 01** (780.000 /
  20.000). La razón es la misma (39), así que el corte del 2,5% no cambia, pero
  **toda ganancia reportada queda 37,5% baja**. Hay que corregirlo.
- **`src/fe.py` no está enchufado** a `src/paso03_fe.py` ni al resto de `run.py`.
- **La VM se apaga sola, y no es un error.** El programa `memcpu` de la cátedra
  (`/home/ds/machina/`) la apaga cuando se cumplen **las tres cosas juntas**: CPU
  bajo 10% por más de 15 min, sin actividad de escritorio por más de 30 min, y
  sin archivos tocados por más de 30 min. Cuida el crédito de Google y **no corta
  una corrida** (mientras entrena, la CPU está alta). Pero si el jueves nos
  quedamos 30 minutos hablando sin tocar nada, se apaga. **No desactivarlo.**
- **El intérprete de la VM es `/home/ds/.venv/bin/python`.** El `python3` del
  sistema no tiene pandas.

---

## 9. Cómo reproducir

En la VM, como usuario `ds`:

```
/home/ds/.venv/bin/python tools/armar_panel.py          # panel + verificación
/home/ds/.venv/bin/python tools/armar_features.py       # 1.280 variables
/home/ds/.venv/bin/python tools/prueba_lags.py          # test del bug de lags
/home/ds/.venv/bin/python tools/ventana_corrida.py      # sección 3
/home/ds/.venv/bin/python tools/corte_probabilidad.py   # secciones 3 y 4
/home/ds/.venv/bin/python tools/calibrar.py             # sección 5
```

Cada script cachea sus predicciones por semilla en `.npy`, así que se puede
cortar y retomar sin perder lo hecho. `calibrar.py` reusa el caché de
`corte_probabilidad.py`.

---

## 10. Primera corrida real del pipeline (202001)

`uv run run.py 202001` en la VM, de punta a punta, con la historia 201901–201912
ya sembrada. **379,6 segundos de los 900 que permite la consigna.**

| paso | segundos | |
|---|---|---|
| 01 Ingesta | 1,5 | csv → parquet |
| 02 Calidad pre | 0,0 | vacío todavía |
| 03 FE | 38,4 | 9 meses, 1.205.820 filas, 1.280 variables |
| 04 Calidad post | 0,0 | vacío todavía |
| 05 Score | 339,3 | incluye entrenar E2 por única vez (166 s) |
| 06 Target con retraso | 0,0 | vacío todavía |
| 07 Dashboard | 0,4 | |
| **total** | **379,6** | límite: 900 |

**Salida:** `output/churn_202001.csv`, 142.929 clientes, **4.636 a estimular** (3,2%).
Cae justo en el rango que habíamos medido para el umbral del 2,5%.

**Lo que esto cambia:** E2 se entrena una sola vez, así que los meses siguientes
cuestan ~214 s, no 380. Entrenar E1 con 5 semillas llevó 161 s, o sea **~32 s por
semilla**. Descontando los ~50 s de costo fijo, entran cómodamente **15 semillas**
(~480 s, total ~540 s) y queda margen. Mi estimación previa de 5 semillas era
demasiado conservadora.

Falta sumar al presupuesto los pasos 02, 04 y 06, que todavía están vacíos.

---

## 11. Canaritos: cuántas de las 1.280 variables sirven de verdad (`tools/canaritos.py`, `tools/escalera_variables.py`)

**Resultado negativo, y de los útiles: recortar variables cuesta plata.**

El método es el clásico. Se agregan 60 columnas de ruido puro —los canaritos— y
se entrena normal. El modelo les va a dar algo de importancia, porque con
suficientes cortes cualquier columna sirve para memorizar. Esa importancia es la
vara: una variable de verdad que no le gana al mejor canarito no está aportando
señal, está aportando ruido con mejor nombre.

Se corrió sobre las tres ventanas del walk-forward de 2019 y con tres semillas
cada una, nueve corridas en total. Una variable se queda si le ganó al ruido en
la mayoría. Una que gana en una sola corrida ganó por azar, que es exactamente
lo que estamos filtrando.

| le ganó al ruido en… | variables |
|---|---|
| las 9 corridas | 16 |
| 6 a 8 corridas | 10 |
| 1 a 5 corridas | 38 |
| ninguna | **1.216** |

Sobreviven **28 de 1.280**. Las más fuertes son las que uno esperaría:
`mcaja_ahorro`, `ctrx_quarter` y su familia de ratios, `Visa_Finiciomora`,
`Visa_mpagospesos`, `mtarjeta_visa_consumo`, `mcuenta_corriente`.

### Pero el que decide es el dinero

Que 1.216 variables pierdan contra el ruido **una por una** no significa que no
aporten **juntas**. Es la diferencia entre importancia marginal y aporte
colectivo, y la única forma de saberlo es medir plata. La escalera prueba
quedarse con las N mejores del ranking, para varios N, sobre el walk-forward
completo de 2019 (201906–201910, tres semillas):

| variables | ganancia | % del techo del modelo | enviados | aciertos | seg/entrenamiento | vs. completo |
|---|---|---|---|---|---|---|
| 40 | 1.208.927.500 | 98,9% | 22.839 | 1.670 | 2,6 s | −5,14% |
| 80 | 1.231.312.500 | 97,0% | 21.705 | 1.662 | 2,9 s | −3,38% |
| 150 | 1.252.762.500 | 98,0% | 21.445 | 1.675 | 4,5 s | −1,70% |
| 300 | 1.243.000.000 | 97,7% | 20.880 | 1.652 | 7,9 s | −2,47% |
| 600 | 1.254.220.000 | 97,5% | 20.432 | 1.651 | 15,7 s | −1,59% |
| **1.280** | **1.274.432.500** | **99,3%** | 20.457 | 1.670 | 27,8 s | — |

**No hay codo.** Ningún escalón más barato queda dentro del 1% del completo, ni
siquiera 600 variables. Recortar a 28 sale 10,7 veces más rápido y cuesta 4,9%
de la ganancia; sobre esta escala son unos 62 millones en cinco meses. Así que
**no se recorta**, y Optuna corre sobre las 1.280.

La explicación más probable es que `feature_fraction = 0,5` ya hace el trabajo:
cada árbol ve la mitad de las columnas, así que el modelo nunca depende de que
una variable sea individualmente fuerte. Podar a mano lo que el muestreo de
columnas ya regulariza es sacarle opciones al modelo sin darle nada a cambio.

### Dos cosas que aparecieron de costado

**El corte deducido acertó en los seis escalones.** La columna "% del techo del
modelo" compara contra lo mejor que se podía sacar de ese mismo modelo eligiendo
el `k` perfecto del mes. Está entre 97,0% y 99,3% **en todos los casos**, con
modelos de 40 variables y de 1.280. O sea que el umbral del 2,5% no es un
acierto de este modelo en particular: la regla de corte está bien aunque el
modelo cambie bastante. Es la primera evidencia de esto que no viene de 2020.

**Los modelos chicos mandan de más.** Con 40 variables se estimulan 22.839
clientes contra 20.457 con 1.280, y se aciertan los mismos 1.670. Esos 2.382
estímulos de diferencia son pérdida pura. Un modelo con menos información no se
vuelve más conservador: se vuelve menos capaz de distinguir, y como el corte es
por probabilidad, la probabilidad mal calibrada se paga mandando de más.

### Cuidado al comparar con las secciones 3 a 5

Acá aparecen dos techos distintos y hay que no mezclarlos:

- **techo del modelo** — lo mejor que se podía sacar de *ese* modelo con el `k`
  perfecto del mes. Es el que usan las secciones 3 a 5 y el comparable.
- **techo perfecto** — un oráculo que manda a todos los BAJA+2 y a nadie más:
  3.255.037.500 en estos cinco meses. Inalcanzable por definición; sirve de
  escala absoluta, no de objetivo.

Medido contra el techo perfecto, el mejor modelo de esta tabla saca 39,2%.
Medido contra el techo del modelo, 99,3%. Son dos preguntas distintas: la
primera es "¿qué tan bueno es el modelo?", la segunda es "¿cortamos donde
había que cortar?".
