# core/creative.py — творчество с режимами

HUBS = frozenset({
    "и", "в", "во", "не", "но", "а", "с", "со", "на", "по", "из", "от", "к", "у", "за",
    "что", "как", "это", "всё", "если", "то", "через", "для", "при", "без", "до", "после",
    "или", "же", "бы", "ли", "чем", "когда", "где", "потому", "так", "только", "уже",
    "я", "ты", "он", "она", "оно", "мы", "вы", "они", "его", "её", "их", "себя"
})

def creative(vertices, links, sentence_words, min_links=2, mode="all"):
    candidates = set()
    for v in vertices:
        for s in links.get(v, set()):
            candidates.update(sentence_words.get(s, set()))

    answers = []
    for x in candidates:
        if x in vertices:
            continue
        linked_count = 0
        for v in vertices:
            if links.get(x, set()) & links.get(v, set()):
                linked_count += 1
        if linked_count < min_links:
            continue
        if linked_count == len(vertices):
            answers.append(x)

    answers = sorted(answers)

    if mode == "entities":
        return [x for x in answers if x not in HUBS]
    if mode == "hubs":
        return [x for x in answers if x in HUBS]
    if mode == "composites":
        return []  # задел на будущее
    return answers