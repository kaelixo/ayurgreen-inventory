import difflib
from typing import List, Tuple
from decimal import Decimal
from app.models.product import Product
from app.schemas.product import DuplicateCandidate

def normalize_text(text: str) -> str:
    return " ".join(text.strip().lower().split())

def find_similar_products(
    new_name: str,
    new_pack_size: Decimal,
    existing_products: List[Product],
    threshold: float = 0.70
) -> List[DuplicateCandidate]:
    candidates = []
    norm_new = normalize_text(new_name)
    
    for p in existing_products:
        norm_existing = normalize_text(p.name)
        ratio = difflib.SequenceMatcher(None, norm_new, norm_existing).ratio()
        
        # Check if words match or ratio is high
        words_new = set(norm_new.split())
        words_existing = set(norm_existing.split())
        overlap = len(words_new & words_existing) / max(len(words_new), 1)

        is_similar = ratio >= threshold or overlap >= 0.75
        
        if is_similar:
            reasons = []
            if ratio >= 0.85:
                reasons.append(f"High name match ({int(ratio * 100)}%)")
            elif overlap >= 0.75:
                reasons.append(f"Significant common keywords ({int(overlap * 100)}%)")
                
            if p.pack_size == new_pack_size:
                reasons.append("Identical pack size")
            else:
                reasons.append(f"Different pack size: existing is {p.pack_size}, new is {new_pack_size}")

            candidates.append(
                DuplicateCandidate(
                    id=p.id,
                    sku=p.sku,
                    name=p.name,
                    pack_size=p.pack_size,
                    category_name=p.category.display_name if p.category else "Unknown",
                    similarity_score=round(max(ratio, overlap), 2),
                    reason="; ".join(reasons)
                )
            )

    candidates.sort(key=lambda x: x.similarity_score, reverse=True)
    return candidates
