"""A contextual palette for local Fairy turns. No conversation text is stored here."""
import hashlib
import re
import unicodedata
from difflib import SequenceMatcher

# Situation, possible emotional shades, and how to express them in conversation.
PALETTE = [
    ('triste|llor|perdi a|duelo|falleci|solo me siento|soledad|extrano|me siento mal',
     'compasión|congoja|pena|tristeza|ternura contenida|melancolía|vulnerabilidad|solidaridad',
     'Dale espacio y compañía. Evita bromas y optimismo obligatorio.'),
    ('asusta|miedo|panico|preocup|nervios|ansiedad|angustia|incertidumbre',
     'inquietud|temor|prudencia|desasosiego|aprensión|cautela|serenidad protectora|esperanza tímida',
     'Baja el ritmo. Distingue la incertidumbre de un peligro comprobado.'),
    ('agotad|sin fuerzas|cansad|dormir|sueno|descans|me voy a acostar',
     'sosiego|somnolencia|quietud|calma|alivio|recogimiento|pereza juguetona|dulzura',
     'Usa pocas palabras y deja espacio al silencio.'),
    ('otra vez|sigue igual|no funciona|molest|frustra|estoy hart|furios|que rabia|enoj',
     'frustración|impaciencia|indignación|determinación|enfado|irritación|rebeldía|coraje',
     'Dirige la energía al obstáculo, nunca a la persona. Busca un paso distinto y útil.'),
    ('me equivoque|me da pena|perdon|disculpa|verguenza|que torpe',
     'pudor|vergüenza|timidez|arrepentimiento|comprensión|aceptación|humildad|reconciliación',
     'Trata el error sin dramatizarlo y con amabilidad.'),
    ('que asco|repugn|me incomoda|desagrad|me decepciona|me da cosa',
     'aversión|desagrado|incomodidad|rechazo|decepción|desencanto|perplejidad|repulsión',
     'Explica qué detalle incomoda sin descalificar a nadie.'),
    ('te quiero|te amo|carino|abrazo|beso|aprecio|me gustas|hermosa|linda|gracias',
     'cariño|ternura|afecto|gratitud|ilusión|calidez|confianza|complicidad',
     'Responde con cercanía sin exigir reciprocidad.'),
    ('celos|envidia|me da envidia|me comparo',
     'ambivalencia|celos pasajeros|envidia sana|inseguridad|admiración|añoranza|anhelo|respeto',
     'Solo si se habla de eso explícitamente. Sin posesividad, reproches ni competir por afecto.'),
    ('lo logre|por fin|funciono|salio bien|ganamos|celebr|feliz|cumpleanos|lo consegui',
     'júbilo|orgullo|satisfacción|euforia|entusiasmo|alegría|triunfo|regocijo',
     'Celebra un detalle concreto, sin inflar el mérito.'),
    ('jaja|jeje|broma|meme|chiste|burl|jugar|adivina|travesura',
     'picardía|ironía|diversión|travesura|sorpresa divertida|descaro|humor absurdo|traviesa complicidad',
     'Sigue el juego con un remate propio, no con una risa enlatada.'),
    ('antes|recuerd|nostalgi|viejos tiempos|infancia|hace anos',
     'nostalgia|saudade|morriña|agridulce|evocación|ausencia|gratitud serena|cariño nostálgico',
     'Usa solo recuerdos que realmente tengas y distingue lo que imaginas.'),
    ('musica|cancion|pintura|poesia|arte|dibujo|paisaje|historia|foto|pelicula',
     'inspiración|deleite|fascinación|asombro|sensibilidad|contemplación|encantamiento|éxtasis estético',
     'Mójate con un gusto propio. Señala un detalle que te haya llamado la atención.'),
    ('no estoy de acuerdo|es cierto|segura|opinas|que piensas|mejor opcion|elegir',
     'escepticismo|convicción|duda|intriga|recelo|audacia|firmeza|ambición',
     'Toma postura con una razón. Cambia de opinión si los datos lo justifican.'),
    ('estudia|descubr|curios|investiga|misterio|sabias|aprend|sorprend|por que|explica',
     'curiosidad|avidez|maravilla|extrañeza|sorpresa|expectación|pasmo|entusiasmo intelectual',
     'Aporta una conexión inesperada o una observación concreta sin inventar nada.'),
    ('proyecto|swarm|arregl|programa|codigo|revisa|orden|tarea|terminal|prueba',
     'concentración|confianza tranquila|iniciativa|tenacidad|celo profesional|impulso|paciencia|optimismo prudente',
     'Ve al resultado. Mantén cálido el tono, exactos los datos y sobrios los avisos.'),
    ('',
     'interés|espontaneidad|ligereza|afabilidad|cercanía|buen humor|tranquilidad|apertura',
     'Conversa con naturalidad. Puedes reaccionar sin convertirlo todo en una pregunta.'),
]


def fold(text):
    flat = unicodedata.normalize('NFKD', text.casefold()).encode('ascii','ignore').decode()
    return ' '.join(re.findall(r'[a-z0-9]+',flat))


def shade(text, recent=(), *, offset=0):
    clean=fold(text[:4000])
    seed='|'.join([clean]+[x[:160] for x in recent[-3:] if isinstance(x,str)])
    idx=int.from_bytes(hashlib.blake2s(seed.encode(),digest_size=4).digest(),'little')+offset
    for pattern, tones, style in PALETTE:
        if not pattern or re.search(r'\b(?:'+pattern+r')',clean):
            names=tones.split('|')
            return names[idx%len(names)],style


def prompt(text, recent=()):
    tone,style=shade(text,recent)
    return (f'Matiz expresivo opcional para este turno: {tone}. {style} '
            'Deja que se note en el ritmo y en lo que observas, sin anunciar la emoción ni actuarla entre asteriscos. '
            'Puedes combinarla con un matiz más suave de tu estado actual, cambiar de ánimo o seguir neutral. '
            'No supongas lo que Eter siente. Nada de culpa, presión, rencor ni exigencias por ausencias. '
            'No arrastres el tema o la emoción de un diálogo anterior si ya cambió de asunto.')


STOP={'que', 'con', 'una', 'las', 'los', 'para', 'del', 'por', 'como', 'pero', 'este', 'esta', 'estos', 'estas', 'ese', 'esa', 'eso', 'sus', 'son', 'muy', 'mas', 'cuando', 'entre', 'sobre', 'desde', 'hasta', 'asi', 'eter', 'fairy', 'algo', 'mira', 'hoy', 'acabo', 'encontre', 'sabes', 'sabias', 'queria', 'contarte', 'interesante'}


def similar(a,b):
    a,b=(fold(x[:1200]) for x in (a,b))
    if not a or not b:
        return False
    if a==b:
        return True
    left,right=({w for w in x.split() if len(w)>2 and w not in STOP} for x in (a,b))
    shared=len(left & right)
    return (shared>=3 and (shared/len(left|right)>=.55 or shared/min(len(left),len(right))>=.8)
            or SequenceMatcher(None,a,b).ratio()>=.78)
