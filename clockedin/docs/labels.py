"""Every text written into the generated documents and reports, per document language (setting doc.language)."""
from clockedin.db import get_setting

LABELS = {
    'it': {
        'head': {'DATA': 'DATA', 'MATTINO': 'MATTINO', 'POMERIGGIO': 'POMERIGGIO', 'SERA': 'SERA',
                 'ENTRATA': 'ENTRATA', 'USCITA': 'USCITA', 'ORE': 'ORE', 'PERMESSI': 'PERMESSI', 'FERIE': 'FERIE',
                 'LUOGO': 'LUOGO', 'TOT': 'TOT'},
        'kind_labels': {'ferie': 'FERIE', 'festivita': 'FESTIVITÀ', 'malattia': 'MALATTIA', 'absence': 'ASSENZA',
                        'permesso_full': 'FERIE'},
        'kind_names': {'workday': 'giorno lavorativo', 'weekend': 'giorno non lavorativo', 'ferie': 'ferie',
                       'festivita': 'festività', 'malattia': 'malattia', 'absence': 'assenza',
                       'permesso_full': 'permesso'},
        'activities': {'office': 'Ufficio', 'phone_call': 'Telefonata', 'in_person_meeting': 'Riunione in presenza',
                       'online_meeting': 'Riunione online', 'remote': 'Remoto', 'trip': 'Trasferta'},
        'places': {'In sede': 'In sede', 'Remoto': 'Remoto', 'Ibrido': 'Ibrido', 'Trasferta': 'Trasferta'},
        'weekdays': ['lunedì', 'martedì', 'mercoledì', 'giovedì', 'venerdì', 'sabato', 'domenica'],
        'months': ['Gennaio', 'Febbraio', 'Marzo', 'Aprile', 'Maggio', 'Giugno', 'Luglio', 'Agosto', 'Settembre',
                   'Ottobre', 'Novembre', 'Dicembre'],
        'detail_head': ['Dalle', 'Alle', 'Durata', 'Tipo attività', 'Note', 'Fonte', 'Evidenza'],
        'internal': 'uso interno', 'real_minus_contract': 'Reale − Contratto', 'extra': 'extra',
        'summary': 'Riepilogo del mese', 'by_source': 'Per fonte', 'type': 'Tipo', 'total': 'Totale',
        'source': 'Fonte', 'total_extra': 'Totale extra (Reale − Contratto)', 'late': 'Ritardo',
        'early': 'Uscita anticipata', 'not_worked': 'Non lavorato', 'leave': 'Permesso',
        'schedule_diff': 'Differenza orario reale/contratto', 'shortfall_group': 'Ritardi / uscite anticipate',
        'leave_group': 'Permessi',
        'report_head': ['Mese', 'Contratto', 'Lavorate', 'Permessi', 'Ferie', 'Extra', 'Netto', 'Giorni in sede',
                        'Giorni da remoto', 'Giorni ibridi', 'Giorni in trasferta'], 'to_date': 'al',
        'report_average': 'Media mensile: {office} giorni in sede, {remote} da remoto, {hybrid} ibridi, {trip} in '
                          'trasferta',
        'decimal': ',', 'vouchers': 'Buoni pasto',
        'report_note': 'Netto {netto} ≠ Extra {extra} (permessi su giorni senza contratto o oltre le ore di contratto)',
    },
    'en': {
        'head': {'DATA': 'DATE', 'MATTINO': 'MORNING', 'POMERIGGIO': 'AFTERNOON', 'SERA': 'EVENING',
                 'ENTRATA': 'IN', 'USCITA': 'OUT', 'ORE': 'HOURS', 'PERMESSI': 'LEAVE', 'FERIE': 'HOLIDAY',
                 'LUOGO': 'PLACE', 'TOT': 'TOTAL'},
        'kind_labels': {'ferie': 'HOLIDAY', 'festivita': 'PUBLIC HOLIDAY', 'malattia': 'SICK', 'absence': 'ABSENCE',
                        'permesso_full': 'HOLIDAY'},
        'kind_names': {'workday': 'working day', 'weekend': 'non-working day', 'ferie': 'holiday',
                       'festivita': 'public holiday', 'malattia': 'sick', 'absence': 'absence',
                       'permesso_full': 'leave'},
        'activities': {'office': 'Office', 'phone_call': 'Phone call', 'in_person_meeting': 'In-person meeting',
                       'online_meeting': 'Online meeting', 'remote': 'Remote', 'trip': 'Business trip'},
        'places': {'In sede': 'Office', 'Remoto': 'Remote', 'Ibrido': 'Hybrid', 'Trasferta': 'Business trip'},
        'weekdays': ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'],
        'months': ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
                   'November', 'December'],
        'detail_head': ['From', 'To', 'Duration', 'Activity', 'Notes', 'Source', 'Evidence'],
        'internal': 'internal use', 'real_minus_contract': 'Real − Contract', 'extra': 'extra',
        'summary': 'Month summary', 'by_source': 'By source', 'type': 'Type', 'total': 'Total', 'source': 'Source',
        'total_extra': 'Total extra (Real − Contract)', 'late': 'Late arrival', 'early': 'Early exit',
        'not_worked': 'Not worked', 'leave': 'Leave', 'schedule_diff': 'Real/contract schedule difference',
        'shortfall_group': 'Late arrivals / early exits', 'leave_group': 'Leave',
        'report_head': ['Month', 'Contract', 'Worked', 'Leave', 'Holiday days', 'Extra', 'Net', 'Office days', 'Remote days',
                        'Hybrid days', 'Trip days'], 'to_date': 'to',
        'report_average': 'Monthly average: {office} days at the office, {remote} remote, {hybrid} hybrid, {trip} on '
                          'business trips',
        'decimal': '.', 'vouchers': 'Meal vouchers',
        'report_note': 'Net {netto} ≠ Extra {extra} (leave on days without contract hours, or beyond them)',
    },
}
LANGUAGES = {'it': 'Italiano', 'en': 'English'}


def labels(conn=None, lang: str | None = None) -> dict:
    """The labels of the document language (default Italian), with the user's own texts for days off."""
    lang = lang or (get_setting(conn, 'doc.language') if conn is not None else 'it')
    lab = LABELS.get(lang, LABELS['it'])
    own = get_setting(conn, 'doc.absence_labels') if conn is not None else {}
    return {**lab, 'kind_labels': {**lab['kind_labels'], **own}}
