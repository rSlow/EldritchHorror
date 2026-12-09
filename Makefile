.PHONY: start stop update reboot build logs init

# Переменная для профиля, чтобы не дублировать
COMPOSE = docker compose --profile prod

# Быстрый запуск уже собранных контейнеров (с профилем)
start:
	$(COMPOSE) up -d

# Остановка и удаление контейнеров (включая удаленные из compose-файла)
stop:
	$(COMPOSE) down --remove-orphans

# Получение обновлений из Git, пересборка образов и перезапуск
update:
	git pull
	$(COMPOSE) up -d --build --remove-orphans
	docker image prune -f

# Перезапуск контейнеров
reboot:
	$(COMPOSE) restart

# Принудительная пересборка без git pull (удобно при локальных правках)
build:
	$(COMPOSE) up -d --build --remove-orphans

# Просмотр логов в реальном времени (будут видны логи всех сервисов профиля prod)
logs:
	$(COMPOSE) logs -f

# Опционально: запуск только утилитарного контейнера (миграции + статика)
# Удобно, если код не менялся, а нужно просто обновить статику
init:
	docker compose --profile init run --rm backend-init