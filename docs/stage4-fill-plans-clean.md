# Сводка прогона Stage 4 — 2 чистые карточки «Свёрла» (2026-09-20)

Прогон штатного pipeline без изменений кода: `bridge/host_executor.py --once`, один батч на 2 карточки, 29 полей в батче на карточку.
Итог: 2/2 done, 0 ошибок, 1 вызов агента, 166 с на обе карточки (~83 с/карточка).
Всего предложений: 19 (8 + 11), из них на ручную проверку — 4 (2 + 2).
Перечислены ТОЛЬКО поля, которые были пустыми, — заполненные (название, артикул) не трогались.
Без источника оставлено 0 предложений — правило валидатора выполнено.

| Карточка | Товар (identity) | Поле | Предложение | Уверенность | Источник | Статус |
|---|---|---|---|---|---|---|
| 330998 | Сверло по металлу ступенчатое 4-22 ЗУБР 29673-4-22 | PROP[32][n0] | ЗУБР | 0.95 | [zubr.ru](https://zubr.ru/) | ok |
| 330998 | Сверло по металлу ступенчатое 4-22 ЗУБР 29673-4-22 | PROP[317][] | 831 | 0.7 | [zubr-rus.ru/...](https://zubr-rus.ru/sverlo-zubr-master-stupenchatoe-po-stalyam-i-cvet-met-bystrorezhushchaya-stal-d-4-30mm-14stup-d-4-30-l-100mm-trekhgran-hv-10mm) | ok |
| 330998 | Сверло по металлу ступенчатое 4-22 ЗУБР 29673-4-22 | PROP[316][] | 1467 | 0.5 | [samorezik.shop/...](https://samorezik.shop/catalog/sverla-po-metallu-zubr) | вручную |
| 330998 | Сверло по металлу ступенчатое 4-22 ЗУБР 29673-4-22 | PROP[47][n0] | Быстрорежущая сталь Р6М5 | 0.6 | [samorezik.shop/...](https://samorezik.shop/catalog/sverla-po-metallu-zubr) | вручную |
| 330998 | Сверло по металлу ступенчатое 4-22 ЗУБР 29673-4-22 | DETAIL_TEXT | <p style="text-align: justify;">Ступенчатое сверло ЗУБР 2967 | 0.75 | [kornor.ru/...](https://kornor.ru/blog/ugolok-pokupatelya/osobennosti-primeneniya-stupenchatykh-sverl.html) | ok |
| 330998 | Сверло по металлу ступенчатое 4-22 ЗУБР 29673-4-22 | PROP_468__n0__VALUE__TEXT_ | <ul style="text-align: justify;"> <li>10 ступеней в диапазон | 0.75 | [kornor.ru/...](https://kornor.ru/blog/ugolok-pokupatelya/osobennosti-primeneniya-stupenchatykh-sverl.html) | ok |
| 330998 | Сверло по металлу ступенчатое 4-22 ЗУБР 29673-4-22 | IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE] | сверло ступенчатое зубр, сверло ступенчатое 4-22 мм, сверло  | 0.7 | [zubr-rus.ru/...](https://zubr-rus.ru/sverlo-zubr-master-stupenchatoe-po-stalyam-i-cvet-met-bystrorezhushchaya-stal-d-4-30mm-14stup-d-4-30-l-100mm-trekhgran-hv-10mm) | ok |
| 330998 | Сверло по металлу ступенчатое 4-22 ЗУБР 29673-4-22 | PROP_506__n0__VALUE__TEXT_ | сверло ступенчатое по металлу зубр 29673-4-22 4-22 мм 10 сту | 0.7 | [zubr-rus.ru/...](https://zubr-rus.ru/sverlo-zubr-master-stupenchatoe-po-stalyam-i-cvet-met-bystrorezhushchaya-stal-d-4-30mm-14stup-d-4-30-l-100mm-trekhgran-hv-10mm) | ok |
| 331000 | Сверло ступенчатое короткое 6,6-11 Karnasch 401050060 | CAT_BASE_LENGTH | 95 | 0.9 | [karnasch.tools/...](https://karnasch.tools/en/all-products/sinking-tools/stub-subland-drills/401050-hss-xe-stub-subland-drill/) | ok |
| 331000 | Сверло ступенчатое короткое 6,6-11 Karnasch 401050060 | PROP[32][n0] | Karnasch | 0.95 | [karnasch.tools/...](https://karnasch.tools/en/all-products/sinking-tools/stub-subland-drills/401050-hss-xe-stub-subland-drill/) | ok |
| 331000 | Сверло ступенчатое короткое 6,6-11 Karnasch 401050060 | PROP[30][n0] | 95 | 0.9 | [karnasch.tools/...](https://karnasch.tools/en/all-products/sinking-tools/stub-subland-drills/401050-hss-xe-stub-subland-drill/) | ok |
| 331000 | Сверло ступенчатое короткое 6,6-11 Karnasch 401050060 | PROP[311][n0] | 47 | 0.4 | [karnasch.tools/...](https://karnasch.tools/en/all-products/sinking-tools/stub-subland-drills/401050-hss-xe-stub-subland-drill/) | вручную |
| 331000 | Сверло ступенчатое короткое 6,6-11 Karnasch 401050060 | PROP[299][] | 784 | 0.5 | [karnasch.tools/...](https://karnasch.tools/en/all-products/sinking-tools/stub-subland-drills/401050-hss-xe-stub-subland-drill/) | вручную |
| 331000 | Сверло ступенчатое короткое 6,6-11 Karnasch 401050060 | PROP[317][] | 831 | 0.7 | [karnasch.tools/...](https://karnasch.tools/en/all-products/sinking-tools/stub-subland-drills/401050-hss-xe-stub-subland-drill/) | ok |
| 331000 | Сверло ступенчатое короткое 6,6-11 Karnasch 401050060 | PROP[47][n0] | Высоколегированная быстрорежущая сталь HSS-XE | 0.8 | [karnasch.tools/...](https://karnasch.tools/en/all-products/sinking-tools/stub-subland-drills/401050-hss-xe-stub-subland-drill/) | ok |
| 331000 | Сверло ступенчатое короткое 6,6-11 Karnasch 401050060 | DETAIL_TEXT | <p style="text-align: justify;">Короткое ступенчатое сверло | 0.8 | [karnasch.tools/...](https://karnasch.tools/en/all-products/sinking-tools/stub-subland-drills/401050-hss-xe-stub-subland-drill/) | ok |
| 331000 | Сверло ступенчатое короткое 6,6-11 Karnasch 401050060 | PROP_468__n0__VALUE__TEXT_ | <ul style="text-align: justify;"> <li>Сверление и зенковка 1 | 0.8 | [karnasch.tools/...](https://karnasch.tools/en/all-products/sinking-tools/stub-subland-drills/401050-hss-xe-stub-subland-drill/) | ok |
| 331000 | Сверло ступенчатое короткое 6,6-11 Karnasch 401050060 | IPROPERTY_TEMPLATES[ELEMENT_META_KEYWORDS][TEMPLATE] | karnasch 401050060, сверло ступенчатое 6,6-11 мм, субланд св | 0.7 | [karnasch.tools/...](https://karnasch.tools/en/all-products/sinking-tools/stub-subland-drills/401050-hss-xe-stub-subland-drill/) | ok |
| 331000 | Сверло ступенчатое короткое 6,6-11 Karnasch 401050060 | PROP_506__n0__VALUE__TEXT_ | сверло ступенчатое karnasch 401050060 короткое для сквозных | 0.7 | [karnasch.tools/...](https://karnasch.tools/en/all-products/sinking-tools/stub-subland-drills/401050-hss-xe-stub-subland-drill/) | ok |

## На что обратить внимание при проверке

- 330998, материал (PROP[316][] и PROP[47][n0], «вручную»): агент честно сомневается — в названии товара заявлено покрытие NiT, а на найденных страницах подтверждена только сталь Р6М5. Если покрытие NiT подтверждается — выбирать вариант с TiN/NiT (код 1857), иначе оставить предложенное.
- 331000, рабочая длина (PROP[311][n0] = 47, «вручную»): взято из заводской таблицы как L2 из тройки 95/47/15 — проверить, что L2 правильно ложится в смысл поля «рабочая длина».
- 331000, хвостовик (PROP[299][] = 784, «вручную»): цилиндрический по таблице производителя (D3=11 мм) — подтвердить перед применением.
- 331000: вес (CAT_BASE_WEIGHT, PROP[49][n0]) и диаметр (PROP[31][n0]) агент не предложил — у товара два диаметра (пилот 6,6 и зенковка 11 мм), в поле с одним числом решение за человеком; вес производитель не публикует.
- 330998: вес, длину (общую и рабочую), диаметр и хвостовик агент не предложил — в открытых источниках этих цифр для 29673-4-22 нет, поля остались пустыми (валидатор убрал неподтверждённые пустышки из плана).

Полные тексты описаний, особенностей и ключевиков — в файлах результатов `knowledge/pipeline/results/330998-07fc24312dd4.json` и `knowledge/pipeline/results/331000-12f0a2f40c8e.json` (в таблице длинные значения обрезаны до 70 символов, ссылки — до домена).
