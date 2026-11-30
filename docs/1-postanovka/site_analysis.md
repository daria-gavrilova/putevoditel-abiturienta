# Анализ сайта РАНХиГС для бота «Путеводитель абитуриента»

Дата: 30.10.2026. Цель — перенести в бота всю информацию с официального сайта, полезную абитуриентам и студентам, в виде вопросов и ответов.

## Как проводился анализ
1. Из карты сайта (`sitemap.xml`, 4036 адресов) отобраны разделы для абитуриентов и студентов: бакалавриат, специалитет, магистратура, аспирантура, колледж, лицей, иностранным абитуриентам, общежития, стипендии и скидки, Студенческий офис, переводы и академические отпуска, ВУЦ, Центр карьеры, медцентр и психологическая служба, доступная среда, олимпиады, день открытых дверей, экскурсии, подготовительные курсы, а также статьи блога о поступлении. Всего около 230 страниц.
2. Из каждой страницы извлечён основной текст, собраны блоки «Вопросы и ответы» (506 пар).
3. Темы сопоставлены с уже имевшимися 97 вопросами бота; недостающие оформлены как новые вопросы с источником, устаревшие ответы обновлены.
4. Числа и даты новых ответов проверены автоматической сверкой с их страницами-источниками (функция `check_source` бота): расхождений нет.

## Что добавлено (41 новый вопрос, 3 ответа обновлены)
- **Поступление:** день открытых дверей, экскурсии, подготовительные курсы, филиалы, институты, специалитет, второе высшее, бюджет и платное одновременно, MBA и переподготовка.
- **Баллы и конкурс:** целевое обучение, отдельная квота (участники СВО и их дети), особая квота, олимпиада Академии, срок действия олимпиад и порядок зачисления олимпиадников, внутренние вступительные испытания, срок действия ЕГЭ.
- **Магистратура (новый раздел):** сроки, документы, вступительные испытания, число программ, формы (очно-заочная, заочная, онлайн), стоимость, отсрочка и перевод на бюджет.
- **Аспирантура и колледж (новый раздел):** поступление в аспирантуру, колледж после 9 класса, лицей.
- **Иностранцам (новые разделы):** поступление по квоте и в общем порядке, миграционный учёт и РВПО.
- **Оплата и поддержка:** коммерческий образовательный кредит, скидки при поступлении (программа лояльности), налоговый вычет, оплата материнским капиталом, поддержка студенческих семей («Единое окно»).
- **Студентам:** академический отпуск, академическая разница при переводе, личный кабинет и электронные справки, ВУЦ, документы для заселения и альтернативное жильё, Центр карьеры, линия психологической помощи, доступная среда.
- **Обновлены:** стоимость обучения (цены 2026/27 по программам), образовательный кредит с господдержкой, психологическая помощь (исправлен номер Telegram).

## Что сознательно не включено
- Новости (3166 страниц), научные разделы, структура и руководство вуза, сведения об образовательной организации (`/sveden/`), страницы мероприятий прошлых лет — не отвечают на вопросы абитуриентов и быстро устаревают.
- Статьи блога о профессиях и общих темах (подготовка к ЕГЭ по предметам, шкалы перевода баллов, расписание ЕГЭ) — не информация о РАНХиГС; из блога взяты только материалы, относящиеся к поступлению и обучению в Академии.
- Подробные таблицы (стоимость по всем 90+ программам, расписания экзаменов) — бот даёт примеры и ссылку на таблицу, чтобы ответ оставался коротким и не устаревал.

## Источники ответов бота (57 страниц и документов)
| № | Название | Адрес | Вопросы бота (id) |
|---|---|---|---|
| 1 | / | https://www.ranepa.ru/ | 15 |
| 2 | Академический отпуск в Президентской академии | https://www.ranepa.ru/akademicheskiy-otpusk/ | 48, 93, 129 |
| 3 | Альтернативное размещение для студентов | https://www.ranepa.ru/alternativnoe-razmeshchenie-dlya-studentov/ | 125 |
| 4 | /articles/obshchezhitie-dlya-studentov-kak-poluchit-mesto-v-obshchezhitii-studentu/ | https://www.ranepa.ru/articles/obshchezhitie-dlya-studentov-kak-poluchit-mesto-v-obshchezhitii-studentu/ | 8 |
| 5 | Аспирантура РАНХиГС: документы, сроки и способы их подачи | https://www.ranepa.ru/aspirantura/osnovnaya-informatsiya/dokumenty-sroki-i-sposoby-ikh-podachi/ | 114 |
| 6 | Стоимость обучения в аспирантуре | https://www.ranepa.ru/aspirantura/osnovnaya-informatsiya/stoimost-obucheniya-i-skidki/ | 114 |
| 7 | Вступительные испытания 2026 года Аспирантура РАНХиГС | https://www.ranepa.ru/aspirantura/osnovnaya-informatsiya/vstupitelnye-ispytaniya/ | 114 |
| 8 | Бакалавриат и специалитет РАНХиГС: поступление, документы, вступительные испытания, цифры приема и стоимость, индивидуальные достижения, квоты | https://www.ranepa.ru/bakalavriat/ | 81, 86, 89, 120, 121 |
| 9 | Олимпиады | https://www.ranepa.ru/bakalavriat/olimpiady/ | 119 |
| 10 | Квоты и преимущества при поступлении на бакалавриат и специалитет РАНХиГС | https://www.ranepa.ru/bakalavriat/osobaya-kvota/ | 103, 133 |
| 11 | Отдельная квота в РАНХиГС | https://www.ranepa.ru/bakalavriat/otdelnaya-kvota/ | 102 |
| 12 | Проходные баллы для поступления на бюджет 2026 году - баллы прошлых лет (2023–2025) на бакалавриат и специалитет РАНХиГС | https://www.ranepa.ru/bakalavriat/prokhodnoy-ball/ | 77 |
| 13 | Стоимость обучения бакалавриата и специалитета: заочная, очная и очно-заочная формы обучения в 2026 году в вузе РАНХиГС | https://www.ranepa.ru/bakalavriat/stoimost-obucheniya/ | 6 |
| 14 | Целевое обучение Бакалавриат и специалитет РАНХиГС | https://www.ranepa.ru/bakalavriat/tselevaya-kvota/ | 101 |
| 15 | Налоговый вычет за обучение: как получить, документы, сумма, через сайт ФСН или ГОСУСЛУГИ | https://www.ranepa.ru/blog/obrazovanie-i-samorazvitie/kak-poluchit-nalogovyy-vychet-za-obuchenie/ | 127 |
| 16 | Дополнительный набор в вузы 2026: сроки и условия | https://www.ranepa.ru/blog/postuplenie-v-vuz/dopolnitelnyy-nabor-v-vuzy-usloviya-i-sroki-zachisleniya/ | 79, 80, 89, 90 |
| 17 | Как получить второе высшее образование бесплатно | https://www.ranepa.ru/blog/postuplenie-v-vuz/kak-poluchit-vtoroe-vysshee-obrazovanie-besplatno/ | 133 |
| 18 | Не поступил в вуз на бюджет: что делать, если не попал в приказ о зачислении | https://www.ranepa.ru/blog/postuplenie-v-vuz/ne-popal-v-prikaz-o-zachislenii-na-byudzhet-chto-delat/ | 81 |
| 19 | Отсрочка от армии при поступлении в: ВУЗ, колледж, аспирантуру, магистратуру | https://www.ranepa.ru/blog/postuplenie-v-vuz/otsrochka-ot-armii-pri-postuplenii-v-kolledzh-vuz-magistraturu-aspiranturu/ | 51, 52, 53 |
| 20 | Сколько действуют результаты ЕГЭ: срок годности баллов, где посмотреть, что делать, если просрочены | https://www.ranepa.ru/blog/postuplenie-v-vuz/skolko-deystvuet-ege-posle-sdachi-dlya-postupleniya/ | 132 |
| 21 | Дополнительное образование в Президентской академии | https://www.ranepa.ru/dopolnitelnoe-obrazovanie/ | 139 |
| 22 | «Единое окно» для молодых семей в Президентской академии | https://www.ranepa.ru/edinoe-okno/ | 106 |
| 23 | Экскурсии по Президентской академии для организованных групп школьников | https://www.ranepa.ru/ekskursii-po-prezidentskoy-akademii/ | 122 |
| 24 | Филиалы Президентской академии | https://www.ranepa.ru/filialy/ | 100 |
| 25 | Гид первокурсника РАНХиГС 2026: всё, что нужно знать об учебе и студенческой жизни | https://www.ranepa.ru/gid-2026/ | 9, 24, 25, 26, 27, 28, 29, 30, 31, 33, 34, 35 … |
| 26 | Инклюзивное образование в Академии | https://www.ranepa.ru/inklyuzivnoe-obrazovanie/ | 138 |
| 27 | Информация иностранным абитуриентам РАНХиГС | https://www.ranepa.ru/inostrannym-abiturientam/ | 116 |
| 28 | Институты и факультеты Президентской академии | https://www.ranepa.ru/instituty-i-fakultety/ | 136 |
| 29 | Лицей Президентской академии - РАНХиГС | https://www.ranepa.ru/litsey-prezidentskoy-akademii/ | 137 |
| 30 | Магистратура: поступление в вуз, места на бюджет/договор в Москве, документы, экзамены и стоимость обучения в РАНХиГС | https://www.ranepa.ru/magistratura/ | 107, 110, 112, 113 |
| 31 | Дистанционная магистратура - онлайн программы обучения, очная, заочная форма, стоимость, поступление в РАНХиГС | https://www.ranepa.ru/magistratura/distantsionnaya-magistratura/ | 111 |
| 32 | Магистратура: стоимость обучения очно, заочно в РАНХиГС в 2026/27 году | https://www.ranepa.ru/magistratura/stoimost-obucheniya/ | 112 |
| 33 | Студенческий офис в Президентской академии | https://www.ranepa.ru/mfc/ | 20, 38, 39, 40, 41, 127, 128, 131 |
| 34 | Миграционный учет. РАНХиГС | https://www.ranepa.ru/migratsionnyy-uchet/ | 117 |
| 35 | /news/priemnaya-komissiya-rankhigs-2026-vse-chto-nuzhno-znat-abiturientu/ | https://www.ranepa.ru/news/priemnaya-komissiya-rankhigs-2026-vse-chto-nuzhno-znat-abiturientu/ | 10, 32, 74 |
| 36 | /news/v-prezidentskoy-akademii-utverzhdeny-izmeneniya-v-pravilakh-priemnoy-kampanii-2026-goda/ | https://www.ranepa.ru/news/v-prezidentskoy-akademii-utverzhdeny-izmeneniya-v-pravilakh-priemnoy-kampanii-2026-goda/ | 17 |
| 37 | Образовательный кредит на обучение в РАНХиГС | https://www.ranepa.ru/obrazovatelnyy-kredit/ | 104 |
| 38 | Общежития Президентской академии | https://www.ranepa.ru/obshchezhitiya/ | 22, 23, 124 |
| 39 | Олимпиады для школьников при Президентской академии РАНХиГС | https://www.ranepa.ru/olymp/ | 118 |
| 40 | День открытых дверей Президентской академии (РАНХиГС) 2026/2027 в Москве | https://www.ranepa.ru/openweek/ | 98 |
| 41 | Переводы и восстановления по высшему образованию, г. Москва | https://www.ranepa.ru/perevody-i-vosstanovleniya/ | 21, 49, 50, 96, 130 |
| 42 | Поступление в общем порядке иностранных абитуриентов в РАНХиГС | https://www.ranepa.ru/postuplenie-v-obshchem-poryadke-inostrannykh-abiturientov/ | 116 |
| 43 | Бакалавриат и специалитет в 2026 - правила приема: документы, этапы поступления и зачисление в РАНХиГС | https://www.ranepa.ru/pravila-priema-bakalavriat/ | 2, 3, 4, 5, 11, 14, 16, 17, 18, 19, 75, 76 … |
| 44 | Правила приема в магистратуру 2026 в РАНХиГС: документы, этапы поступления и зачисление | https://www.ranepa.ru/pravila-priema-magistratura/ | 108, 109 |
| 45 | Курсы подготовки к ЕГЭ в Москве от преподавателей РАНХиГС | https://www.ranepa.ru/pre-university/ | 99 |
| 46 | Психологическая служба Президентской академии | https://www.ranepa.ru/psikhologicheskaya-sluzhba-rankhigs/ | 57 |
| 47 | Скидки на обучение в РАНХиГС - программа лояльности для студентов вуза | https://www.ranepa.ru/skidki/ | 105 |
| 48 | Специалитет: поступление в вуз Москвы, стоимость обучения, документы, вступительные испытания, цифры приема | https://www.ranepa.ru/specialitet/ | 135 |
| 49 | Среднее профессиональное образование: поступление, документы, приемная кампания | https://www.ranepa.ru/srednee-professionalnoe-obrazovanie/ | 115 |
| 50 | Стипендии и поддержка: инвестируем в ваше будущее | https://www.ranepa.ru/stipendii/ | 7, 71 |
| 51 | /sveden/grants/ | https://www.ranepa.ru/sveden/grants/ | 7, 71 |
| 52 | /sveden/paid_edu/ | https://www.ranepa.ru/sveden/paid_edu/ | 6 |
| 53 | Центр карьеры РАНХиГС | https://www.ranepa.ru/tsentr-karery/ | 126 |
| 54 | Документ PDF: -2026.pdf | https://www.ranepa.ru/upload/doc/news/%D0%91%D0%B0%D0%BA%D0%B0%D0%BB%D0%B0%D0%B2%D1%80%D0%B8%D0%B0%D1%82%20-%20%D1%81%D1%80%D0%BE%D0%BA%D0%B8%20%D0%BF%D1%80%D0%B8%D0%B5%D0%BC%D0%B0%202026.pdf | 1, 12, 13, 79 |
| 55 | Документ PDF: Perechen_VI-2026.pdf | https://www.ranepa.ru/upload/doc/pk/2026/Perechen_VI-2026.pdf | 78 |
| 56 | Документ PDF: min_ball_2026.pdf | https://www.ranepa.ru/upload/doc/pk/2026/min_ball_2026.pdf | 78, 88 |
| 57 | Военный учебный центр РАНХиГС | https://www.ranepa.ru/vuts/ | 123 |

## Источники данных разделов «Проходные баллы» и «Подобрать программу»
| Данные | Адрес | Файл в боте |
|---|---|---|
| Проходные баллы 2023–2025 (страница «Проходной балл») | https://www.ranepa.ru/bakalavriat/prokhodnoy-ball/ | `data/passing_scores.csv` |
| Перечень вступительных испытаний 2026 (PDF) | https://www.ranepa.ru/upload/doc/pk/2026/Perechen_VI-2026.pdf | `data/exams.json` |
| Минимальное количество баллов 2026 (PDF) | https://www.ranepa.ru/upload/doc/pk/2026/min_ball_2026.pdf | `data/min_scores.json` |
| Информация о результатах приёма 2025 (PDF) | https://www.ranepa.ru/upload/doc/pk/Result_priem_2025.pdf | `data/admission_2025.csv` |
| Мониторинг качества приёма и отчёты о самообследовании 2023–2025 | https://www.ranepa.ru/sveden/document/ | `data/official_aggregates.json` |
| Карта сайта (sitemap) для отбора страниц | https://www.ranepa.ru/sitemap.xml | `анализ сайта` |
