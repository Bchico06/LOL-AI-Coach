# LOL AI Coach - Roadmap

Estado: 🟢 v1.0.0 Completado

Versión actual: v1.0.0

---

# Filosofía

Cada sprint debe terminar con una aplicación funcional.

Nunca desarrollar funcionalidades sin una infraestructura sólida.

No saltar etapas.

---

# Sprint 1 - Infraestructura

Estado: 🟢 Completado

## Objetivo

Construir la arquitectura base del proyecto.

## Tareas

- [x] Crear repositorio
- [x] Crear estructura de carpetas
- [x] Configuración mediante YAML
- [x] Loader de configuración
- [x] Logger
- [x] StateMachine
- [x] BackgroundService
- [x] ApplicationContext
- [x] EventBus
- [x] Application
- [x] Documentación inicial

Resultado esperado:

La aplicación inicia correctamente y mantiene sus servicios en segundo plano.

---

# Sprint 2 - League Detection

Estado: 🟢 Completado

## Objetivo

Detectar automáticamente el estado del cliente de League.

## Tareas

- [x] League Client API
- [x] Detectar cliente abierto
- [x] Detectar lobby
- [x] Detectar cola
- [x] Detectar Champion Select
- [x] Detectar Loading Screen
- [x] Detectar partida
- [x] Detectar fin de partida

Resultado esperado

La aplicación conoce en todo momento el estado de League.

---

# Sprint 3 - Window Service

Estado: 🟢 Completado

## Objetivo

Administrar la ventana del juego.

## Tareas

- [x] Obtener HWND
- [x] Resolución
- [x] Posición
- [x] Monitor
- [x] Fullscreen
- [x] Borderless
- [x] Minimized
- [x] Foreground

Resultado esperado

Obtener toda la información de la ventana sin capturar imágenes.

---

# Sprint 4 - Capture Service

Estado: 🟢 Completado

## Objetivo

Capturar imágenes.

## Tareas

- [x] MSS
- [x] Captura completa
- [x] Captura parcial
- [x] Captura del minimapa
- [x] HUD
- [x] Scoreboard
- [x] Guardado opcional

Resultado esperado

Captura estable a 1 FPS.

---

# Sprint 5 - Vision

Estado: 🟢 Completado

## Objetivo

Integrar Qwen.

## Tareas

- [x] VisionProvider
- [x] QwenProvider
- [x] Cliente llama.cpp
- [x] PromptBuilder
- [x] Respuesta JSON
- [x] Parser

Resultado esperado

Enviar imágenes al modelo.

Recibir JSON estructurado.

---

# Sprint 6 - League Data

Estado: 🟢 Completado

## Objetivo

Construir el GameState.

## Datos

- [x] Campeón
- [x] Nivel
- [x] Oro
- [x] CS
- [x] Objetos
- [x] Hechizos
- [x] Cooldowns
- [x] Dragones
- [x] Barón
- [x] Torres
- [x] Tiempo
- [x] KDA

Resultado esperado

Objeto GameState completamente poblado.

---

# Sprint 7 - Decision Engine

Estado: 🟢 Completado

## Objetivo

Tomar decisiones.

## Tareas

- [x] Motor de reglas
- [x] Priorización
- [x] Cooldowns
- [x] Objetivos
- [x] Rotaciones
- [x] Teamfights
- [x] Recall
- [x] Alertas

Resultado esperado

Generación de consejos sin necesidad del LLM cuando sea posible.

---

# Sprint 8 - Coach Engine

Estado: 🟢 Completado

## Objetivo

Fusionar reglas e IA.

Entradas

- League API
- Vision
- Memory

Salida

Consejo único.

Resultado esperado

Coach completamente funcional.

---

# Sprint 9 - Piper

Estado: 🟢 Completado

## Objetivo

Síntesis de voz.

## Tareas

- [x] Cola
- [x] Prioridades
- [x] Evitar repetición
- [x] Cancelación
- [x] Cooldown

Resultado esperado

El coach habla únicamente cuando corresponde.

---

# Sprint 10 - Overlay

Estado: 🟢 Completado

## Objetivo

Interfaz gráfica.

## Tareas

- [x] Overlay transparente
- [x] Click-through
- [x] Alertas
- [x] Minimap Alerts
- [x] Indicadores
- [x] Estado del coach

Resultado esperado

Overlay profesional.

---

# Sprint 11 - Memory

Estado: 🟢 Completado

## Objetivo

Dar memoria al coach.

## Tareas

- [x] Últimos consejos
- [x] Cooldowns
- [x] Eventos recientes
- [x] Historial

Resultado esperado

Evitar recomendaciones repetidas.

---

# Sprint 12 - Optimización

Estado: 🟢 Completado

## Objetivo

Reducir latencia.

## Tareas

- [x] Caché
- [x] Threads
- [x] Queue
- [x] Benchmark
- [x] Profiling

Objetivo

<300 ms por ciclo.

---

# Sprint 13 - Configuración

Estado: 🟢 Completado

## Tareas

- [x] Profiles
- [x] Idioma
- [x] Volumen
- [x] FPS
- [x] Modelo
- [x] Voz

Resultado esperado

Configuración completa desde YAML.

---

# Sprint 14 - Testing

Estado: 🟢 Completado

## Objetivo

Cobertura superior al 80%.

---

# Sprint 15 - Packaging

Estado: 🟢 Completado

## Objetivo

Distribución.

## Tareas

- [x] PyInstaller
- [x] Instalador
- [x] Setup
- [x] Auto Update

---

# v1.0

Objetivo

Coach completamente funcional.

Características

- Detección automática de League
- Espera en segundo plano
- Captura inteligente
- Qwen2.5-VL
- Piper
- Overlay
- League Client API
- Motor de reglas
- Memoria
- Configuración
- Logging
- Arquitectura desacoplada

---

# Futuro (v2)

- [ ] Soporte para TFT
- [ ] Soporte para Valorant
- [ ] Soporte para CS2
- [ ] Plugin System
- [ ] Dashboard Web
- [ ] Estadísticas
- [ ] Replay Analysis
- [ ] Entrenamiento personalizado
- [ ] Multi-model AI
- [ ] Auto Updater