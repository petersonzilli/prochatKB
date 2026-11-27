"""Problems reported in Portuguese with code, line, excerpt and suggestion (aop-language §10)."""

from __future__ import annotations

from dataclasses import dataclass, field

from aopkb.core.errors import AopkbError

SUGGESTIONS = {
    "L001": "Acrescente a chave obrigatória; o cabeçalho pede aop, versao, nome, descricao, entradas, saidas, recursos e limites.",
    "L002": "Use só as chaves do cabeçalho, uma vez cada e na ordem da especificação.",
    "L003": "Use dois espaços por nível de recuo, sem tabulação.",
    "L004": "Escreva o identificador como dominio.subdominio/nome, em minúsculas.",
    "L005": "Termine a escolha com outro:, depois de todos os casos quando.",
    "L006": "Cada valor aparece em um único caso; junte os casos ou retire a repetição.",
    "L007": "Comece a linha com uma das instruções da linguagem.",
    "L008": "Use só as opções da instrução, uma vez cada.",
    "L009": "Declare o teto do laço com no maximo.",
    "L010": "Termine o bloco de para cada com coletar <campo>, e use coletar só ali.",
    "L011": "Fixe a versão com .vN ou siga as compatíveis com .vN+.",
    "L012": "Coloque o comentário na linha de cima da instrução que ele explica.",
    "L013": "Confira a expressão: campos, textos entre aspas e os operadores ==, !=, <, <=, >, >=, em, e, ou, nao.",
    "L014": "Retire a instrução que vem depois do fim, ou mova-a para antes.",
    "L015": "Declare as opções obrigatórias do nó agêntico.",
    "L016": "Declare cada desfecho com a classe: nome (recusa) ou nome (encaminhado).",
    "L017": "escolher_de restringe um único campo; deixe um campo em campos.",
    "L018": "Escreva cada alçada como nome: papel, papel (qualquer um) ou nome: papel + papel (todos).",
    "C101": "Use um campo do vocabulário ou peça ao arquiteto do domínio para incluí-lo.",
    "C102": "Use um nome que exista no catálogo do domínio ou no catálogo comum.",
    "C103": "Publique a AOP chamada antes, ou confira o identificador e a versão.",
    "C104": "Confira os parâmetros e as saídas no contrato do que é chamado.",
    "C105": "Use buscar para efeito retrieve, os verbos agênticos para os nós agênticos e executar para os demais.",
    "C106": "Peça ao dono para marcar o item como compartilhado, ou use um item do seu domínio.",
    "C151": "Ações de modelo levam instrucao; as demais não levam.",
    "C152": "Declare em pos_condicao o que precisa valer depois da navegação.",
    "C153": "Declare objetivo, capacidades e autorizacao em planejar.",
    "C201": "Passe um valor do tipo esperado, ou converta-o por uma função do catálogo.",
    "C202": "Uma condição é lógica e lê só campos disponíveis.",
    "C203": "Mova o passo para depois do passo que grava o campo.",
    "C204": "Devolva todas as saídas obrigatórias em todos os caminhos.",
    "C205": "Termine cada caminho em devolver ou encerrar como.",
    "C206": "Cada iteração tem estado próprio: grave campos novos e colete o resultado.",
    "C207": "Declare o desfecho em desfechos, com a classe.",
    "C208": "Use um tipo de saída do vocabulário compatível com o campo gravado.",
    "C301": "Desfaça o ciclo: uma AOP não chega a si mesma pelas chamadas.",
    "C302": "Fatore o trecho numa AOP e chame-a, ou declare o par distinto com aopkb aop distinto.",
    "C401": "Acrescente o recurso em recursos.",
    "C402": "Retire o recurso de recursos, ou use-o num passo.",
    "C403": "Declare a alçada em alcadas, com os papéis que a detêm.",
    "C404": "Use só capacidades dentro do teto de escopo do plano.",
    "C451": "Envie um campo de classe aceita pelo recurso, por exemplo um resumo sem dados pessoais.",
    "C501": "Declare prazo e tratamento: toda espera e toda ação têm limite.",
    "C502": "Reduza tentativas ou prazos, ou revise o teto com a política do domínio.",
    "C503": "Declare investigacao em agencia.",
    "C601": "Declare a escrita como escrita_independente no catálogo, ou rode o laço em sequência.",
    "C602": "Use em paralelo ate K com K dentro da concorrência das integrações.",
    "C702": "Declare pos_condicao nas escritas e pre_condicao nas ações irreversíveis.",
    "C801": "Declare idempotencia: chave na integração de escrita.",
    "C802": "Confirme com o solicitante, ou peça a alçada, antes da ação irreversível.",
    "C803": "A ação irreversível é a última escrita do caminho.",
    "C951": "O plano termina só com desfechos da chamada que substitui e preserva as invariantes.",
}


@dataclass
class Problem:
    code: str
    line: int
    message: str
    excerpt: str = ""
    column: int = 0
    width: int = 0
    hints: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.hints and self.code in SUGGESTIONS:
            self.hints = [SUGGESTIONS[self.code]]

    def render(self) -> str:
        head = f"{self.code} · linha {self.line} · {self.message}" if self.line else f"{self.code} · {self.message}"
        out = [head]
        if self.excerpt:
            out.append("  " + self.excerpt)
            if self.width:
                out.append("  " + " " * self.column + "^" * self.width)
        out.extend(self.hints)
        return "\n".join(out)

    def to_json(self) -> dict[str, object]:
        return {"codigo": self.code, "linha": self.line, "mensagem": self.message, "trecho": self.excerpt,
                "sugestao": "\n".join(self.hints)}


class AopSyntaxError(AopkbError):
    def __init__(self, problems: list[Problem]) -> None:
        super().__init__("\n\n".join(p.render() for p in problems))
        self.problems = problems


def mark(excerpt: str, token: str) -> tuple[int, int]:
    """Column and width of `token` inside an excerpt, for the caret line."""
    i = excerpt.find(token)
    return (i, len(token)) if i >= 0 else (0, 0)
