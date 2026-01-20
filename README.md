
## Quick Start

```bash
# 1) Install dependencies
pip install -r requirements.txt

# 2) Run both stages via main
python main.py 

# Or run stages separately
python part1_transform.py --input "Вихідні дані.xlsx" --output output.xlsx --log-level INFO
python part2_upload.py --input output.xlsx --strict-mapping --log-level INFO
```

## Upload Modes
--mode append (стандартний): Просто додає нові дані до списку. Якщо хочете, щоб старі дані при цьому не видалялися, використовуйте команду --no-clear-existing.

--mode update: Тільки оновлює вже існуючі записи. Щоб програма зрозуміла, що саме оновлювати, треба вказати конкретні поля для порівняння.

--mode both: Універсальний режим — він додає нові записи та одночасно оновлює ті, що вже є в систем

## Reliability

Налаштування для стабільної роботи:

Порції та повтори: Можна налаштувати, якими обсягами передавати дані (--chunk-size) та скільки разів намагатися знову, якщо стався збій у мережі.

Тестовий запуск (--dry-run): Дуже корисна функція. Програма покаже, що вона збирається зробити, але не буде вносити жодних реальних змін. Це дозволяє перевірити все перед фінальним запуском.