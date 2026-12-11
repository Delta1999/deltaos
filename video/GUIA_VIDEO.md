# Guía para grabar el vídeo de DeltaOS

## Enfoque

**Idea:** no es «un panel con funciones», es **un asistente que vive en tu PC, te ve, te oye y trabaja contigo**. Todo el vídeo es una sola conversación en directo, sin cortes de pantalla ni montaje de capturas: la gracia es que se vea que es real.

- **Versión principal:** 3–4 min, para YouTube, en horizontal.
- **Versión corta:** 45–60 s con lo mejor (escenas 1, 3 y 6), para Reels/Shorts.
- **Arco:** despierta → te ve → lo enseña en pantalla → controla el PC → llama a su equipo de IAs → toca el mundo físico → se va a dormir.
- **Regla:** habla con frases cortas y naturales, como a una persona. Delta tarda 1–3 s en contestar: espera, no te pises. Eso se recorta luego.

## Antes de grabar (10 min)

1. **Prueba que Delta tiene cuota.** El 25/11 Gemini Live falló por créditos agotados. Despiértalo («Delta, hola») y habla un minuto; si cae a «RECONECTANDO», no grabes todavía.
2. **Revisa el arranque:** en `assistant.log` las líneas `🩺 servicios:` y `🔊 audio:` deben estar en OK.
3. **Privacidad (lo más importante).** El panel y las respuestas pueden enseñar SMS, notificaciones del móvil, memoria, agenda, IP/dominio de tu tailnet, claves en «Config» y nombres de tus apuntes. Antes de grabar:
   - Di «**No me molestes 60 minutos**» (no «silencio total»: eso lo deja mudo).
   - Activa «No molestar» de KDE y cierra Telegram, WhatsApp Web, correo y pestañas personales.
   - **No abras «Config»**, ni la terminal con rutas personales, ni «¿Qué recuerdas de…?» sin haberlo ensayado antes.
   - Pregunta solo cosas de las que ya sepas la respuesta.
4. **Escritorio limpio:** fondo neutro, sin iconos sueltos, panel completo en la pantalla que grabes.
5. **Elige el tema** (lo que más se ve): «Diseño de Apple» (cristal) o «Diseño de Nothing» (punteado/oscuro). Puedes cambiarlo en cámara en la escena 2.
6. **Hardware que quieras enseñar encendido:** impresora (mejor imprimiendo algo), Fire TV del salón, móvil conectado por KDE Connect, GoPro si enseñas visión.
7. **Ensaya todo el guion una vez sin grabar.** Anota qué frase falla y cámbiala.

## Cómo grabar

Hay un grabador instalado (GPU Screen Recorder, flatpak) y un script que ya lo deja configurado:

```bash
video/grabar.sh
```

- La **primera vez** KDE pregunta qué pantalla grabar: elige la del panel. Lo recuerda; para elegir otra, `video/grabar.sh elegir`.
- **Ctrl+C** para parar. Guarda en `~/Vídeos/deltaos-<fecha>.mp4`.
- Va a 60 fps y lleva **3 pistas de audio**: 1) tu voz + la de Delta mezcladas, 2) solo tu micro, 3) solo el sonido del PC (voz de Delta, música, tele). Así puedes subir o bajar cada una al editar.
- El micro es el **«sin eco»** que ya usa Delta: puedes hablar con los altavoces puestos sin que se te cuele su voz dos veces. Aun así, sube el micro a un nivel sano (en la prueba salía bajo, −37 dB de pico): habla a 20–30 cm.
- Arráncalo, espera 3 s en silencio (sirve de respiro para cortar) y empieza.

## Guion por escenas

Frases tomadas de la chuleta del panel (las que ya funcionan). Entre paréntesis, qué ve el espectador.

| # | Escena | Qué dices | Qué se ve |
|---|--------|-----------|-----------|
| 0 | **Apertura** (10 s) | Nada: 3 s de orbe en reposo. Luego «**Delta**». | La esfera de alambre, estado «EN REPOSO»; al despertar se pone roja (te escucha). |
| 1 | **Te ve** | «¿Qué ves en mi pantalla?» → «Mira lo que estoy haciendo, sígueme mientras monto esto» | Punto rojo REC mientras mira cada 1,5 s; describe lo que hay. «Deja de mirar» lo corta. |
| 2 | **Se transforma** | «Cambia el diseño» · «Pon el orbe 2» · «Pon el reloj negro» | Salta de Nothing a Apple Liquid Glass; el orbe sólido que se deforma con tu voz; el reloj de esferas. Lo más vistoso en poco tiempo. |
| 3 | **Internet en pantalla** | «Busca cuánto cuesta el PETG en Amazon» → «Ponme en pantalla el mapa de Sevilla» → (con un informe abierto) «Subraya en rojo las cifras» | Tarjetas y visor flotando; el informe se edita solo por voz. «Deshaz» lo revierte. |
| 4 | **Maneja el PC** | «Sube el volumen al 40 %» · «Pon el modo oscuro» · «Lista las ventanas» · «Pásala al otro monitor» | Los cambios ocurren en vivo en el escritorio. Una orden con efecto visible tras otra. |
| 5 | **Su equipo de IAs** (el plato fuerte) | «Enséñame el equipo» → «Que el equipo arregle…» (algo pequeño y seguro, en un repo de pruebas) | Ventana Equipo: plan, línea de tiempo entre Claude/Codex/Antigravity, cuotas, botón «Adelante». Es lo más distinto de cualquier otro asistente. |
| 6 | **Mundo físico** | «¿Cómo va la impresión?» · «Ponme la tele» o «Pon Netflix en la tele del salón» · «Pon música lo-fi» | Estado real de la impresora (solo lectura); la tele de verdad cambiando; música. |
| 7 | **Su vida diaria** | «¿Qué me toca estudiar hoy?» · «Enséñame mis hábitos» → «Apunta que hoy hice ejercicio» | La rejilla de hábitos se pinta; el plan de estudio con calendario. |
| 8 | **El deck táctil** | Pulsa «Deck» en la cabecera; toca una tecla; arrastra el deslizador de brillo | Estilo Tahoe: cristal líquido sobre fondo vivo, widgets de sol/luna, equipo y temperatura. Es puro «guau» visual; deja 8–10 s en silencio con música. |
| 9 | **Cierre** | «Pasar C.O.S.» (comprueba todos los sistemas) → «Gracias, ya está» | Sistemas en verde y Delta se duerme. Final con la esfera y el nombre **Delta.OS**. |

**Orden para un corte de 60 s:** 0 → 2 → 1 → 5 → 9.

### Qué evitar en cámara

- **Modo teclado** (doble clic en la conversación): sigue yendo a OmniRoute y falla (avería del 03/12).
- **«Investigar»**: se eliminó el 10/11.
- **SMS, responder mensajes, «Apaga el ordenador», ejecutar en terminal**: piden confirmación o tienen efecto real.
- **Memoria, notas, notificaciones del móvil**: salen datos personales.
- **Botón «Apagar» del panel y botón Armoury de la Ally**: cierran/esconden Delta a mitad de grabación.

## Después

- **Edición:** el MP4 sale listo para subir. Para recortar sin recodificar: `ffmpeg -ss 00:00:12 -to 00:01:40 -i entrada.mp4 -c copy salida.mp4`. Si quieres montaje con títulos y subtítulos, las skills `short-editing` y `clips` están instaladas y sirven para el corte vertical.
- **Mezcla de audio:** baja la pista 3 si Delta suena más fuerte que tú; usa la 2 para limpiar tu voz.
- **Vertical:** la pantalla es ancha; en 9:16 recorta al centro (el orbe y la hora quedan en medio).
- **Música:** una pista suave bajo las escenas 8 y 9; nada con copyright si lo vas a subir.
- **Miniatura:** captura del orbe 2 sobre fondo Apple o el reloj negro con la frase «Mi asistente de voz, hecho por mí».
