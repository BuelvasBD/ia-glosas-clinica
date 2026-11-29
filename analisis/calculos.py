"""Anexo A del informe: todos los cálculos de los capítulos 0, 2, 3, 4 y 5.

Si cambia un supuesto, se modifica aquí, se vuelve a ejecutar y se actualiza la tabla del informe.
  python analisis/calculos.py            -> tabla en consola + analisis/tabla_calculos.csv
"""
import csv
from pathlib import Path

# ---------------- Datos del caso (enunciado, sección 2) ----------------
ATENCIONES = 15_000
CORTAS, HOSP = 12_000, 3_000
PAL_CORTA, PAL_HOSP = 1_500, 15_000
FACTURACION = 18_000_000_000
GLOSA_INICIAL, PERDIDA_DEF = 0.10, 0.04
CAUSA_CIE10, CAUSA_SOPORTE, CAUSA_TARIFA = 0.45, 0.30, 0.25
AUDITORES, HIST_AUDITOR_DIA = 6, 120
PICO_FRACCION, PICO_DIAS = 0.60, 5

# ---------------- Supuestos propios ----------------
TOK_PALABRA = 1.8          # base conservadora (se mide con src/medir_tokens.py)
INSTRUCCIONES = 600        # tokens de prompt por llamada
SAL_PEQ = 40               # JSON corto
SAL_GRANDE_CORTA, SAL_GRANDE_HOSP = 300, 600
FRAC_DUDOSAS = 0.25        # pasan al modelo grande
DIAS_HABILES, HORAS_DIA, PPM = 22, 8, 238
TRM = 3630.89
PRECIO_HAIKU = (0.10, 0.50)    # USD por millón (entrada, salida)
PRECIO_SONNET = (2.0, 10.0)
AWS_G6E_HORA = 1.861
TPS_PEQ, TPS_GRANDE = 6_000, 1_500   # tokens/s de prefill en L40S (supuesto)
GIB = 2 ** 30
L40S_USD, SERVIDOR_USD = 9_970, 10_000
IMPLEMENTACION = 40_000_000
VIDA_MESES = 36
ENERGIA, SOPORTE = 600_000, 4_000_000
DET_CIE10, DET_SOPORTE, CORRECCION = 0.70, 0.50, 0.80

filas = []


def f(cap, concepto, valor, unidad, formula):
    filas.append((cap, concepto, valor, unidad, formula))
    return valor


# ---------------- Cap. 0 ----------------
palabras = f(0, "Palabras/mes", CORTAS * PAL_CORTA + HOSP * PAL_HOSP, "palabras", "12.000x1.500 + 3.000x15.000")
f(0, "% palabras de hospitalización", round(100 * HOSP * PAL_HOSP / palabras, 1), "%", "45M/63M")
cap_dia = f(0, "Capacidad auditores/día", AUDITORES * HIST_AUDITOR_DIA, "hist/día", "6 x 120")
pico_dia = f(0, "Pico/día", ATENCIONES * PICO_FRACCION / PICO_DIAS, "hist/día", "15.000 x 60% / 5")
f(0, "Pico vs capacidad", round(pico_dia / cap_dia, 2), "x", "1.800/720")
h_lectura = f(0, "Horas de lectura total/mes", round(palabras / PPM / 60), "h", "63M palabras / 238 ppm / 60")
h_disp = f(0, "Horas disponibles auditores", AUDITORES * DIAS_HABILES * HORAS_DIA, "h", "6 x 22 x 8")
f(0, "Auditores equivalentes para leer todo", round(AUDITORES * (palabras / PPM / 60) / h_disp, 1), "auditores",
  "6 x horas lectura / horas disponibles")

# ---------------- Cap. 2 ----------------
tok_corta = f(2, "Tokens por llamada corta", PAL_CORTA * TOK_PALABRA + INSTRUCCIONES, "tokens", "1.500 x 1.8 + 600")
tok_hosp = f(2, "Tokens por llamada hospitalización", PAL_HOSP * TOK_PALABRA + INSTRUCCIONES, "tokens",
             "15.000 x 1.8 + 600")
in_peq = f(2, "Entrada modelo pequeño/mes", CORTAS * tok_corta + HOSP * tok_hosp, "tokens", "todas las historias")
out_peq = f(2, "Salida modelo pequeño/mes", ATENCIONES * SAL_PEQ, "tokens", "15.000 x 40")
in_gr = f(2, "Entrada modelo grande/mes", FRAC_DUDOSAS * in_peq, "tokens", "25% de las historias")
out_gr = f(2, "Salida modelo grande/mes", FRAC_DUDOSAS * (CORTAS * SAL_GRANDE_CORTA + HOSP * SAL_GRANDE_HOSP),
           "tokens", "3.000x300 + 750x600")
in_tot = f(2, "Entrada total/mes", in_peq + in_gr, "tokens", "pequeño + grande")
out_tot = f(2, "Salida total/mes", out_peq + out_gr, "tokens", "pequeño + grande")
f(2, "Entrada total/día promedio", in_tot / 30, "tokens/día", "/30")
f(2, "Entrada total/día pico", in_tot * PICO_FRACCION / PICO_DIAS, "tokens/día", "x60%/5")
f(2, "Factor pico/promedio", round((PICO_FRACCION / PICO_DIAS) / (1 / 30), 1), "x", "(0,6/5)/(1/30)")
c_peq = f(2, "Costo API pequeño (Haiku 5.5)", round(in_peq / 1e6 * PRECIO_HAIKU[0] + out_peq / 1e6 * PRECIO_HAIKU[1], 2),
          "USD/mes", "in x 0,10 + out x 0,50")
c_gr = f(2, "Costo API grande (Sonnet 5.5)", round(in_gr / 1e6 * PRECIO_SONNET[0] + out_gr / 1e6 * PRECIO_SONNET[1], 2),
         "USD/mes", "in x 2 + out x 10")
c_api = f(2, "Costo API total", round(c_peq + c_gr, 2), "USD/mes", "suma")
f(2, "Costo API total", round(c_api * TRM), "COP/mes", f"x TRM {TRM}")
f(2, "Costo API con Batch (-50 %)", round(c_api / 2, 2), "USD/mes", "x 0,5")
f(2, "AWS g6e.xlarge 24/7", round(AWS_G6E_HORA * 730, 2), "USD/mes", "1,861 x 730")
f(2, "Horas GPU requeridas (pequeño)", round(in_peq / TPS_PEQ / 3600, 1), "h/mes", "in / 6.000 tok/s")
f(2, "Horas GPU requeridas (grande)", round(in_gr / TPS_GRANDE / 3600, 1), "h/mes", "in / 1.500 tok/s")
for tpp in (1.5, 2.1):  # sensibilidad
    ic = PAL_CORTA * tpp + INSTRUCCIONES
    ih = PAL_HOSP * tpp + INSTRUCCIONES
    ip = CORTAS * ic + HOSP * ih
    costo = ip / 1e6 * PRECIO_HAIKU[0] + out_peq / 1e6 * PRECIO_HAIKU[1] + \
        FRAC_DUDOSAS * ip / 1e6 * PRECIO_SONNET[0] + out_gr / 1e6 * PRECIO_SONNET[1]
    f(2, f"Sensibilidad {tpp} tok/palabra: entrada", ip * (1 + FRAC_DUDOSAS), "tokens", "misma fórmula")
    f(2, f"Sensibilidad {tpp} tok/palabra: costo API", round(costo, 2), "USD/mes", "misma fórmula")

# ---------------- Cap. 3 ----------------
P32, P7 = 32.5e9, 7.6e9
f(3, "Pesos 32B FP16", round(P32 * 2 / GIB, 1), "GiB", "32,5e9 x 2 B")
f(3, "Pesos 32B Q8", round(P32 * 8.5 / 8 / GIB, 1), "GiB", "32,5e9 x 8,5/8 B")
f(3, "Pesos 32B Q4", round(P32 * 4.5 / 8 / GIB, 1), "GiB", "32,5e9 x 4,5/8 B")
kv32 = f(3, "KV por token 32B", 2 * 64 * 8 * 128 * 2, "bytes", "2x64x8x128x2")
f(3, "KV 32B a 32.768 tok (FP16)", round(kv32 * 32_768 / GIB, 2), "GiB", "")
f(3, "KV 32B a 32.768 tok (FP8)", round(kv32 / 2 * 32_768 / GIB, 2), "GiB", "")
f(3, "Pesos 7B Q4", round(P7 * 4.5 / 8 / GIB, 1), "GiB", "7,6e9 x 4,5/8 B")
kv7 = 2 * 28 * 4 * 128 * 2
f(3, "KV 7B a 32.768 tok (FP16)", round(kv7 * 32_768 / GIB, 2), "GiB", "2x28x4x128x2 x 32.768")
total_gpu = round(P32 * 4.5 / 8 / GIB, 1) + round(P7 * 4.5 / 8 / GIB, 1) + 2 * 3.0 + 2 * 4.0 + 4 * 1.75
f(3, "Total en una L40S", round(total_gpu, 1), "GiB", "17 + 4 + 2x3 + 2x4 + 4x1,75")

# ---------------- Cap. 4 ----------------
hw_usd = f(4, "Hardware OpenStack (2xL40S + plataforma)", 2 * L40S_USD + SERVIDOR_USD, "USD", "2x9.970 + 10.000")
hw_cop = f(4, "Hardware OpenStack", round(hw_usd * TRM), "COP", "x TRM")
inversion = f(4, "Inversión inicial", hw_cop + IMPLEMENTACION, "COP", "hardware + implementación")
amort = round(hw_cop / VIDA_MESES)
costo_mes = f(4, "Costo mensual OpenStack", amort + ENERGIA + SOPORTE, "COP/mes", "amort 36m + energía + soporte")

# ---------------- Cap. 5 ----------------
f(5, "Glosa inicial/mes", FACTURACION * GLOSA_INICIAL, "COP", "18.000M x 10%")
perdida = f(5, "Pérdida definitiva/mes", FACTURACION * PERDIDA_DEF, "COP", "18.000M x 4%")
atacable = f(5, "Pérdida atacable/mes", (CAUSA_CIE10 + CAUSA_SOPORTE) * perdida, "COP", "(45%+30%) x 720M")


def escenario(nombre, det_c, det_s):
    ahorro = round((perdida * CAUSA_CIE10 * det_c + perdida * CAUSA_SOPORTE * det_s) * CORRECCION)
    f(5, f"Ahorro {nombre}", ahorro, "COP/mes", "(324M x det CIE10 + 216M x det soporte) x 80%")
    neto = f(5, f"Ahorro neto {nombre}", ahorro - costo_mes, "COP/mes", "ahorro - costo plataforma")
    f(5, f"Payback {nombre}", round(inversion / neto, 2), "meses", "inversión / neto")
    f(5, f"Retorno 12 meses {nombre}", round(100 * (12 * neto - inversion) / inversion), "%",
      "(12 x neto - inversión) / inversión")


escenario("base", DET_CIE10, DET_SOPORTE)
escenario("pesimista", DET_CIE10 / 2, DET_SOPORTE / 2)
f(5, "Punto de equilibrio (detección uniforme)", round(100 * costo_mes / (atacable * CORRECCION), 2), "%",
  "costo / (atacable x 80%)")


def fmt(v):
    if isinstance(v, float) and not v.is_integer():
        return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{int(v):,}".replace(",", ".")


if __name__ == "__main__":
    salida = Path(__file__).with_name("tabla_calculos.csv")
    with salida.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Cap.", "Concepto", "Valor", "Unidad", "Fórmula / origen"])
        for fila in filas:
            w.writerow(fila)
    for cap, concepto, valor, unidad, formula in filas:
        print(f"{cap:<3} {concepto:<45} {fmt(valor):>18} {unidad:<10} {formula}")
    print(f"\nGuardado en {salida.name}")
