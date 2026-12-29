"""Katalog peraturan ala database hukum (Hukumonline/JDIH) di atas korpus RCIP."""
import re
from datetime import date

from sqlalchemy import distinct, exists, func, or_, select, text
from sqlalchemy.orm import Session
from app.shared.storage import object_exists

from app.corpus.effectivity import expiry_fields
from app.corpus.models import (Document, DocumentVersion, Provision, ProvisionVersion, RegulatorySource, Relationship,
                               TaxonomyLabel)
# ---------------------------------------------------------------- normalisasi input
_WS = re.compile(r"\s+")
_YEAR = re.compile(r"((?:19|20)\d{2})\s*$")


def normalise_title(raw: str | None) -> str:
    """Judul: buang spasi di pinggir dan spasi ganda."""
    return _WS.sub(" ", (raw or "").strip())


_NO_TAHUN = re.compile(r"^(?:NO\.?|NOMOR)\s*(\d+)\s+TAHUN\s+(\d{4})$", re.I)


def normalise_number(raw: str | None) -> str:
    """Bentuk kanonik nomor (FR-RKM-008): '1 /POJK.04/2021' → '1/POJK.04/2021'.
    Konvensi "No. 3 Tahun 2025" / "Nomor 3 tahun 2025" diseragamkan menjadi 'NOMOR 3 TAHUN 2025' (BR-RKM-008-2).
    Selain itu huruf dan angka tidak diubah."""
    n = re.sub(r"\s*/\s*", "/", normalise_title(raw))
    m = _NO_TAHUN.match(n)
    return f"NOMOR {m.group(1)} TAHUN {m.group(2)}" if m else n


# Pola nomor yang lazim per jenis instrumen. Nomor yang tidak cocok TETAP diterima, hanya ditandai
# NUMBER_FORMAT_ANOMALY (FR-RKM-008 a), karena penomoran di lapangan beragam.
_NOMOR = r"NOMOR \d+ TAHUN \d{4}"
_PATTERNS = {
    "POJK": rf"^\d+/POJK\.\d{{2}}/\d{{4}}$|^{_NOMOR}$",
    "SEOJK": rf"^\d+/SEOJK\.\d{{2}}/\d{{4}}$|^{_NOMOR}$",
    "PBI": rf"^\d+/\d+/PBI/\d{{4}}$|^{_NOMOR}$",
    "PADG": rf"^\d+/\d+/PADG/\d{{4}}$|^{_NOMOR}$",
    "PADK": rf"^\d+/\d+/PADK/\d{{4}}$|^\d+/PADK/\d{{4}}$|^{_NOMOR}$",
    "PDK": rf"^\d+/\d+/PDK/\d{{4}}$|^\d+/PDK/\d{{4}}$|^{_NOMOR}$",
    "UU": rf"^{_NOMOR}$", "PERPPU": rf"^{_NOMOR}$", "PP": rf"^{_NOMOR}$", "PERPRES": rf"^{_NOMOR}$",
}


def number_anomaly(number: str | None, instrument_type: str | None) -> bool:
    """True bila nomor tidak cocok dengan pola lazim jenis instrumennya (jenis lain/tak dikenal: tidak dinilai)."""
    pat = _PATTERNS.get((instrument_type or "").upper())
    return bool(pat) and not re.match(pat, normalise_number(number), re.I)


_PREFIX = re.compile(r"^(UU|PP|POJK|SEOJK|PBI|PADG|PADK|PDK)\s+(?=\d)", re.I)


_NOMOR_SEBELUM_GARIS_MIRING = re.compile(r"^(?:no\.?|nomor)\s*(?=\d+[a-z]?/)")


def number_key(raw: str | None) -> str:
    """Kunci pembanding nomor (FR-RKM-008 c): 'POJK 4/POJK.05/2021' dan '4/pojk.05/2021' dianggap sama.
    Awalan jenis instrumen di depan angka dibuang bila jenis itu juga tertulis di dalam nomor."""
    n = normalise_number(raw).lower()
    m = _PREFIX.match(n)
    if m and m.group(1).lower() in n[m.end():]:
        n = n[m.end():]
    # 'Nomor 1/POJK.03/2026' dan '1/POJK.03/2026' adalah identitas yang sama
    return _NOMOR_SEBELUM_GARIS_MIRING.sub("", n)


# ---------------------------------------------------------------- identitas dokumen (jenis + nomor + tahun)
_TYPE_ALIASES = {
    "UNDANG-UNDANG": "UU", "UNDANG UNDANG": "UU", "PERATURAN PEMERINTAH": "PP",
    "PERATURAN PEMERINTAH PENGGANTI UNDANG-UNDANG": "PERPPU", "PERPU": "PERPPU", "PERATURAN PRESIDEN": "PERPRES",
    "PERATURAN OJK": "POJK", "PERATURAN OTORITAS JASA KEUANGAN": "POJK",
    "SURAT EDARAN OJK": "SEOJK", "SURAT EDARAN OTORITAS JASA KEUANGAN": "SEOJK",
    "PERATURAN BANK INDONESIA": "PBI", "PERATURAN ANGGOTA DEWAN GUBERNUR": "PADG",
}
_ISSUER_ALIASES = {
    "ojk": "otoritas jasa keuangan", "bi": "bank indonesia", "pemerintah": "pemerintah republik indonesia",
    "pemerintah ri": "pemerintah republik indonesia", "presiden ri": "pemerintah republik indonesia",
    "presiden republik indonesia": "pemerintah republik indonesia",
}
_TYPE_PREFIX = re.compile(r"^(?:PERPPU|PERPRES|SEOJK|POJK|PADG|PADK|PDK|PBI|UU|PP)\s+(?=(?:NO\b|NO\.|NOMOR\b|\d))", re.I)
_PLAIN_NUMBER = re.compile(r"^(?:(?:no\.?|nomor)\s*)?(\d+)(?:\s+tahun\s+|/)(\d{4})$")


def canonical_type(raw: str | None) -> str:
    """Jenis instrumen baku ('Undang-Undang' -> 'UU'); jenis lain hanya dirapikan dan dibuat huruf besar."""
    t = normalise_title(raw).upper()
    return _TYPE_ALIASES.get(t, t)


def identity_number(raw: str | None) -> str:
    """Nomor untuk membandingkan identitas: 'PP 10 Tahun 2026', 'No. 010 Tahun 2026' dan '10/2026' setara."""
    n = number_key(_TYPE_PREFIX.sub("", normalise_number(raw))).lower()
    m = _PLAIN_NUMBER.match(n)
    return f"nomor {int(m.group(1))} tahun {m.group(2)}" if m else n


def _issuer_key(raw: str | None) -> str:
    i = normalise_title(raw).lower()
    return _ISSUER_ALIASES.get(i, i)


def _same_number_documents(db: Session, raw: str | None, exclude_id=None) -> list[Document]:
    key = identity_number(raw)
    return [d for d in db.scalars(select(Document)) if d.id != exclude_id and identity_number(d.canonical_number) == key]


def find_twin(db: Session, raw: str | None, instrument_type: str | None, exclude_id=None):
    """Untuk menolak pendaftaran ganda: nomor sama DAN jenis sama (atau salah satu jenisnya tidak dikenal)."""
    kind = canonical_type(instrument_type)
    for d in _same_number_documents(db, raw, exclude_id):
        other = canonical_type(d.instrument_type)
        if other == kind or other not in _PATTERNS or kind not in _PATTERNS:
            return d
    return None


def match_identity(db: Session, raw: str | None, instrument_type: str | None, issuer: str | None = None,
                   year: int | None = None) -> tuple[Document | None, list[Document]]:
    """Pencocokan otomatis: (dokumen, []) bila pasti; (None, []) bila dokumen baru;
    (None, [kandidat]) bila ambigu sehingga harus diputuskan manusia."""
    kind = canonical_type(instrument_type)
    found = _same_number_documents(db, raw)
    same = [d for d in found if canonical_type(d.instrument_type) == kind]
    if not same:
        return None, [d for d in found if canonical_type(d.instrument_type) not in _PATTERNS]
    if len(same) > 1:
        return None, same
    doc = same[0]
    if issuer and doc.issuer and _issuer_key(issuer) != _issuer_key(doc.issuer):
        return None, same
    known_year = extract_year(doc.canonical_number) or doc.year
    if year and known_year and year != known_year:
        return None, same
    return doc, []


def find_same_number(db: Session, raw: str | None, exclude_id=None):
    """Dokumen yang nomornya sama setelah dinormalisasi; None bila belum ada."""
    key = number_key(raw)
    for d in db.scalars(select(Document)):
        if d.id != exclude_id and number_key(d.canonical_number) == key:
            return d
    return None


def extract_year(canonical_number: str | None) -> int | None:
    """Tahun dari akhir nomor ('.../2022', 'NOMOR 10 TAHUN 2026'); None bila tidak ada."""
    m = _YEAR.search(canonical_number or "")
    year = int(m.group(1)) if m else None
    # hanya tahun yang sah (ck_document_year: 1945–2100); angka lain di akhir nomor bukan tahun
    return year if year is not None and 1945 <= year <= 2100 else None


def _like(term: str) -> str:
    """Pola ILIKE aman: tanda % _ \\ dari pengguna diperlakukan sebagai huruf biasa."""
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# ---------------------------------------------------------------- pencarian pasal berfilter
def search_provisions(db: Session, q: str, limit: int = 10, *, instrument_type: str | None = None,
                      status: str | None = None, year: int | None = None, issuer: str | None = None,
                      as_of: date | None = None, theme: list[str] | None = None,
                      population: list[str] | None = None, label_state: str | None = None) -> list[dict]:
    """Hanya pasal dari versi TERBIT. as_of = hanya versi yang berlaku pada tanggal itu."""
    where = ["dv.state = 'PUBLISHED'", "pv.text_search @@ plainto_tsquery('indonesian', :q)"]
    params: dict = {"q": q, "n": limit}
    if instrument_type:
        where.append("d.instrument_type = :itype")
        params["itype"] = instrument_type
    if status:
        where.append("d.status = :status")
        params["status"] = status
    if year:
        where.append("d.year = :year")
        params["year"] = year
    if issuer:
        where.append("d.issuer = :issuer")
        params["issuer"] = issuer
    for key, dimension, values in (("themes", "THEME", theme), ("populations", "POPULATION", population),
                                   ("any_state", None, None)):
        if values:
            clause = f"lb.dimension = '{dimension}' AND lb.value = ANY(:{key})"
            params[key] = list(values)
        elif dimension is None and label_state and not (theme or population):
            clause = "TRUE"
        else:
            continue
        state = "lb.state <> 'REMOVED'"
        if label_state:
            state, params["label_state"] = "lb.state = :label_state", label_state
        where.append(f"EXISTS (SELECT 1 FROM corpus.taxonomy_label lb WHERE lb.document_id = d.id "
                     f"AND {state} AND {clause})")
    if as_of:
        where.append("""dv.effective_date = (SELECT max(x.effective_date) FROM corpus.document_version x
                        WHERE x.document_id = d.id AND x.state = 'PUBLISHED' AND x.effective_date <= :as_of)""")
        params["as_of"] = as_of
    rows = db.execute(text(f"""
        SELECT pv.id, pv.text, p.number_label, d.id AS document_id, d.canonical_number, d.title_id,
               d.instrument_type, d.status, d.year, dv.version_number, dv.effective_date, dv.end_date,
               ts_rank(pv.text_search, plainto_tsquery('indonesian', :q)) AS rank,
               ts_headline('indonesian', pv.text, plainto_tsquery('indonesian', :q),
                           'StartSel="[[", StopSel="]]", MaxWords=45, MinWords=20') AS snippet
        FROM corpus.provision_version pv
        JOIN corpus.provision p ON p.id = pv.provision_id
        JOIN corpus.document_version dv ON dv.id = pv.document_version_id
        JOIN corpus.document d ON d.id = dv.document_id
        WHERE {' AND '.join(where)}
        ORDER BY rank DESC, d.canonical_number, pv.sequence LIMIT :n"""), params).all()
    return [{"provision_version_id": str(r.id), "text": r.text, "snippet": r.snippet, "number_label": r.number_label,
             "document_id": str(r.document_id), "canonical_number": r.canonical_number, "title_id": r.title_id,
             "instrument_type": r.instrument_type, "status": r.status, "year": r.year,
             "version_number": r.version_number, "effective_date": str(r.effective_date),
             **expiry_fields(r.end_date),
             "rank": float(r.rank)} for r in rows]


# ---------------------------------------------------------------- katalog peraturan
def _has_label(label_state, *conditions):
    state = TaxonomyLabel.state == label_state if label_state else TaxonomyLabel.state != "REMOVED"
    return exists().where(TaxonomyLabel.document_id == Document.id, state, *conditions)


def _doc_filter(stmt, q, instrument_type, status, year, issuer, label, theme=None, population=None,
                label_state=None):
    for term in (q or "").split():
        pat = _like(term)
        stmt = stmt.where(or_(Document.canonical_number.ilike(pat, escape="\\"),
                              Document.title_id.ilike(pat, escape="\\")))
    if instrument_type:
        stmt = stmt.where(Document.instrument_type == instrument_type)
    if status:
        stmt = stmt.where(Document.status == status)
    if year:
        stmt = stmt.where(Document.year == year)
    if issuer:
        stmt = stmt.where(Document.issuer == issuer)
    if label:
        stmt = stmt.where(_has_label(label_state, TaxonomyLabel.value == label))
    # dalam satu dimensi: salah satu nilai (OR); antar filter: semuanya harus terpenuhi (AND)
    for dimension, values in (("THEME", theme), ("POPULATION", population)):
        if values:
            stmt = stmt.where(_has_label(label_state, TaxonomyLabel.dimension == dimension,
                                         TaxonomyLabel.value.in_(values)))
    if label_state and not (label or theme or population):
        stmt = stmt.where(_has_label(label_state))
    return stmt


def search_documents(db: Session, q: str | None = None, *, instrument_type: str | None = None,
                     status: str | None = None, year: int | None = None, issuer: str | None = None,
                     label: str | None = None, sort: str = "newest", limit: int = 20, offset: int = 0,
                     theme: list[str] | None = None, population: list[str] | None = None,
                     label_state: str | None = None) -> dict:
    """Cari peraturan lewat nomor/judul (setiap kata harus cocok) + filter. Mengembalikan {total, items}."""
    base = _doc_filter(select(Document), q, instrument_type, status, year, issuer, label,
                       theme, population, label_state)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    if sort == "oldest":
        order = (Document.year.asc().nulls_last(), Document.canonical_number)
    elif sort == "title":
        order = (func.lower(Document.title_id), Document.canonical_number)
    else:
        order = (Document.year.desc().nulls_last(), Document.canonical_number)
    docs = db.scalars(base.order_by(*order).limit(limit).offset(offset)).all()
    ids = [d.id for d in docs]
    versions: dict = {}
    labels: dict = {}
    if ids:
        for dv in db.scalars(select(DocumentVersion).where(DocumentVersion.document_id.in_(ids))):
            versions.setdefault(dv.document_id, []).append(dv)
        for lb in db.scalars(select(TaxonomyLabel).where(TaxonomyLabel.document_id.in_(ids),
                                                         TaxonomyLabel.state != "REMOVED")):
            labels.setdefault(lb.document_id, []).append({"dimension": lb.dimension, "value": lb.value,
                                                          "state": lb.state})
    items = []
    for d in docs:
        vs = versions.get(d.id, [])
        pub = [v for v in vs if v.state == "PUBLISHED"]
        # penanda dokumen mengikuti versi terbit yang berlaku hari ini (aturan sama dengan tampilan per tanggal)
        current = max((v for v in pub if v.effective_date <= date.today()),
                      key=lambda v: (v.effective_date, v.version_number), default=None)
        items.append({
            **expiry_fields(current.end_date if current else None),
            "id": str(d.id), "canonical_number": d.canonical_number, "number_display": normalise_number(d.canonical_number),
            "title_id": normalise_title(d.title_id), "instrument_type": d.instrument_type, "issuer": d.issuer,
            "status": d.status, "year": d.year, "enacted_date": str(d.enacted_date) if d.enacted_date else None,
            "promulgated_date": str(d.promulgated_date) if d.promulgated_date else None, "gazette_ref": d.gazette_ref,
            "labels": labels.get(d.id, []), "version_count": len(vs), "published_count": len(pub),
            "latest_effective_date": str(max(v.effective_date for v in pub)) if pub else None})
    return {"total": total, "limit": limit, "offset": offset, "items": items}


def facets(db: Session) -> dict:
    """Isi dropdown filter katalog + jumlah dokumen per nilai."""
    def counts(col, desc=False):
        order = col.desc() if desc else func.count().desc()
        return [{"value": v, "count": c} for v, c in
                db.execute(select(col, func.count()).where(col.is_not(None)).group_by(col).order_by(order, col))]
    lab = [{"dimension": dim, "value": val, "count": c} for dim, val, c in db.execute(
        select(TaxonomyLabel.dimension, TaxonomyLabel.value, func.count(distinct(TaxonomyLabel.document_id)))
        .where(TaxonomyLabel.state != "REMOVED").group_by(TaxonomyLabel.dimension, TaxonomyLabel.value)
        .order_by(TaxonomyLabel.dimension, TaxonomyLabel.value))]
    return {"instrument_type": counts(Document.instrument_type), "status": counts(Document.status),
            "issuer": counts(Document.issuer), "year": counts(Document.year, desc=True), "label": lab}


# ---------------------------------------------------------------- tampilan "berlaku per tanggal"
def provisions_as_of(db: Session, doc: Document, as_of: date) -> dict:
    """Pasal yang berlaku pada tanggal as_of = versi TERBIT dengan tanggal berlaku <= as_of yang paling baru."""
    dv = db.scalar(select(DocumentVersion).where(
        DocumentVersion.document_id == doc.id, DocumentVersion.state == "PUBLISHED",
        DocumentVersion.effective_date <= as_of).order_by(DocumentVersion.effective_date.desc(),
                                                          DocumentVersion.version_number.desc()).limit(1))
    if dv is None:
        first = db.scalar(select(func.min(DocumentVersion.effective_date)).where(
            DocumentVersion.document_id == doc.id, DocumentVersion.state == "PUBLISHED"))
        return {"as_of": str(as_of), "version": None, "later_version": None,
                "earliest_effective_date": str(first) if first else None, "provisions": []}
    later = db.scalar(select(func.min(DocumentVersion.effective_date)).where(
        DocumentVersion.document_id == doc.id, DocumentVersion.state == "PUBLISHED",
        DocumentVersion.effective_date > as_of))
    rows = db.execute(select(ProvisionVersion, Provision).join(Provision, Provision.id == ProvisionVersion.provision_id)
                      .where(ProvisionVersion.document_version_id == dv.id)
                      .order_by(ProvisionVersion.sequence)).all()
    return {"as_of": str(as_of),
            "version": {"id": str(dv.id), "version_number": dv.version_number, "effective_date": str(dv.effective_date),
                        **expiry_fields(dv.end_date)},
            "later_version": str(later) if later else None, "earliest_effective_date": None,
            "provisions": [{"provision_version_id": str(pv.id), "number_label": p.number_label,
                            "path": p.hierarchical_path, "text": pv.text} for pv, p in rows]}


# ---------------------------------------------------------------- hierarchy induk-anak
HIERARCHY_TYPE = "IMPLEMENTS"  # sumber melaksanakan target: sumber = anak (pelaksana), target = induk


def document_hierarchy(db: Session, doc: Document, max_depth: int = 10) -> dict:
    """Induk dan anak (banyak-ke-banyak) dari relasi IMPLEMENTS yang CONFIRMED. depth = jarak terpendek."""
    edges: dict = {}

    def walk(here, there) -> tuple[dict, bool]:
        depth, frontier = {doc.id: 0}, [doc.id]
        for level in range(1, max_depth + 2):  # satu tingkat ekstra hanya untuk mengetahui ada yang terpotong
            if not frontier:
                break
            rows = db.scalars(select(Relationship).where(
                here.in_(frontier), Relationship.relation_type == HIERARCHY_TYPE, Relationship.state == "CONFIRMED")
                .order_by(Relationship.created_at, Relationship.id)).all()
            frontier = []
            for r in rows:
                other = getattr(r, there.key)
                if level > max_depth:
                    if other not in depth:
                        return depth, True
                    continue
                edges.setdefault((r.target_document_id, r.source_document_id), {})[r.id] = r
                if other not in depth:
                    depth[other] = level
                    frontier.append(other)
        return depth, False

    up, cut_up = walk(Relationship.source_document_id, Relationship.target_document_id)
    down, cut_down = walk(Relationship.target_document_id, Relationship.source_document_id)
    found = {d.id: d for d in db.scalars(select(Document).where(Document.id.in_(set(up) | set(down))))}

    def summary(d: Document) -> dict:
        return {"id": str(d.id), "canonical_number": normalise_number(d.canonical_number),
                "title_id": normalise_title(d.title_id), "instrument_type": d.instrument_type, "status": d.status}

    def nodes(depth: dict) -> list[dict]:
        rows = [{**summary(found[i]), "depth": n} for i, n in depth.items() if i != doc.id]
        return sorted(rows, key=lambda x: (x["depth"], x["canonical_number"]))

    return {"document": summary(doc), "ancestors": nodes(up), "descendants": nodes(down),
            "edges": [{"parent_document_id": str(p), "child_document_id": str(c),
                       "relationships": [{"id": str(r.id), "citing_provision_version_id":
                                          str(r.citing_provision_version_id) if r.citing_provision_version_id else None}
                                         for r in rels.values()]} for (p, c), rels in edges.items()],
            "truncated": cut_up or cut_down}


# detail peraturan + relasi
REL_OUT = {"AMENDS": "mengubah", "REVOKES": "mencabut", "PARTIALLY_REVOKES": "mencabut sebagian",
           "SUPERSEDES": "menggantikan", "REFERS_TO": "merujuk", "IMPLEMENTS": "melaksanakan"}
REL_IN = {"AMENDS": "diubah oleh", "REVOKES": "dicabut oleh", "PARTIALLY_REVOKES": "dicabut sebagian oleh",
          "SUPERSEDES": "digantikan oleh", "REFERS_TO": "dikutip oleh", "IMPLEMENTS": "dilaksanakan oleh"}

def document_detail(db: Session, doc: Document, include_drafts: bool = False,
                    include_unconfirmed_relations: bool = False) -> dict:
    vs = db.scalars(select(DocumentVersion).where(DocumentVersion.document_id == doc.id)
                    .order_by(DocumentVersion.version_number)).all()
    if not include_drafts:
        vs = [v for v in vs if v.state in ("PUBLISHED", "WITHDRAWN")]
    counts = dict(db.execute(select(ProvisionVersion.document_version_id, func.count())
                             .where(ProvisionVersion.document_version_id.in_([v.id for v in vs]))
                             .group_by(ProvisionVersion.document_version_id)).all()) if vs else {}
    labels = [{"dimension": lb.dimension, "value": lb.value, "state": lb.state} for lb in db.scalars(
        select(TaxonomyLabel).where(TaxonomyLabel.document_id == doc.id, TaxonomyLabel.state != "REMOVED"))]
    rels = db.scalars(select(Relationship).where(or_(Relationship.source_document_id == doc.id,
                                                     Relationship.target_document_id == doc.id))
                      .order_by(Relationship.created_at.desc())).all()
    if not include_unconfirmed_relations:
        rels = [r for r in rels if r.state == "CONFIRMED"]
    other_ids = {r.target_document_id if r.source_document_id == doc.id else r.source_document_id for r in rels}
    others = {d.id: d for d in db.scalars(select(Document).where(Document.id.in_(other_ids)))} if other_ids else {}
    relations = []
    for r in rels:
        out = r.source_document_id == doc.id
        o = others.get(r.target_document_id if out else r.source_document_id)
        if o is None:
            continue
        relations.append({"id": str(r.id), "relation_type": r.relation_type, "direction": "out" if out else "in",
                          "label": (REL_OUT if out else REL_IN).get(r.relation_type, r.relation_type),
                          "state": r.state, "note": r.note,
                          "other": {"id": str(o.id), "canonical_number": normalise_number(o.canonical_number),
                                    "title_id": normalise_title(o.title_id), "status": o.status}})
    return {
        "id": str(doc.id), "canonical_number": doc.canonical_number, "number_display": normalise_number(doc.canonical_number),
        "title_id": normalise_title(doc.title_id), "instrument_type": doc.instrument_type, "issuer": doc.issuer,
        "status": doc.status, "year": doc.year, "enacted_date": str(doc.enacted_date) if doc.enacted_date else None,
        "promulgated_date": str(doc.promulgated_date) if doc.promulgated_date else None, "gazette_ref": doc.gazette_ref,
        "labels": labels,
                "source": ({"id": str(src.id), "name": src.name, "status": src.status}
                   if (src := db.get(RegulatorySource, doc.source_id)) else None),
        "versions": [{"id": str(v.id), "version_number": v.version_number, "state": v.state,
                      "effective_date": str(v.effective_date), "extraction_method": v.extraction_method,
                      **expiry_fields(v.end_date), "effectivity_metadata": v.effectivity_metadata or {},
                      "provision_count": counts.get(v.id, 0), "origin_url": v.origin_url, "file_name": v.file_name,
                      "size_bytes": v.size_bytes, "has_file": object_exists(v.canonical_text_ref)} for v in vs],
        "relations": relations,
        "cited_by": [r for r in relations if r["direction"] == "in" and r["relation_type"] == "REFERS_TO"],
    }