"""Limite de taxa do conector: janela deslizante por chave, com memória limitada.

O conector recebe chaves vindas da internet (o código anônimo do ChatGPT, a sessão, o IP). Sem teto, um cliente que troca
de chave a cada pedido faria o dicionário crescer até acabar a memória. Aqui as chaves paradas há mais tempo saem primeiro
quando o teto é atingido. O contador é do processo (a API roda num processo só), e as travas deixam usar entre threads.

Uma chave sai da memória um minuto (a janela) depois do último pedido dela, mesmo que nenhum pedido novo chegue: um
temporizador faz a faxina, e só existe enquanto houver chave guardada. É o que garante a frase da política de privacidade
de que o IP fica na memória por até um minuto.

Um pedido passa por vários limites (o do usuário, o do IP, o global). ``permitir_todos`` conta o pedido em todos ou em
nenhum: um pedido barrado pelo limite do usuário não gasta a cota do IP nem a global, que são de outras pessoas também.

``Execucao`` limita a CPU: poucas execuções ao mesmo tempo, fila curta e tempo máximo. O servidor grátis tem 2 processadores
e também atende o sistema web; quando lota, a resposta sai na hora ("tente de novo"), sem pedido parado esperando.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as TempoEsgotado
from typing import Any, Callable, Deque, Optional, Sequence, Tuple


class LimiteDeTaxa:
    def __init__(self, maximo: int, janela_segundos: float, max_chaves: int = 50_000,
                 relogio: Callable[[], float] = time.monotonic):
        if maximo < 1 or janela_segundos <= 0 or max_chaves < 1:
            raise ValueError("maximo, janela_segundos e max_chaves precisam ser positivos.")
        self.maximo, self.janela, self.max_chaves, self._relogio = maximo, janela_segundos, max_chaves, relogio
        self._eventos: "OrderedDict[str, Deque[float]]" = OrderedDict()
        self._trava = threading.Lock()
        self._faxina: Optional[threading.Timer] = None

    def permitir(self, chave: str) -> Tuple[bool, int]:
        """``(True, 0)`` e conta o pedido se cabe mais um; senão ``(False, segundos até caber)``, sem contar."""
        with self._trava:
            agora = self._relogio()
            espera = self._espera(chave, agora)
            if espera:
                return False, espera
            self._contar(chave, agora)
            return True, 0

    def espera(self, chave: str) -> int:
        """0 se cabe mais um pedido; senão os segundos até caber. Só olha: não conta o pedido."""
        with self._trava:
            return self._espera(chave, self._relogio())

    def contar(self, chave: str) -> None:
        with self._trava:
            self._contar(chave, self._relogio())

    def _espera(self, chave: str, agora: float) -> int:
        fila = self._eventos.get(chave)
        if fila is None:
            return 0
        while fila and agora - fila[0] >= self.janela:
            fila.popleft()
        if len(fila) < self.maximo:
            return 0
        return max(1, math.ceil(self.janela - (agora - fila[0])))

    def _contar(self, chave: str, agora: float) -> None:
        fila = self._eventos.get(chave)
        if fila is None:
            fila = self._eventos[chave] = deque()
        else:
            self._eventos.move_to_end(chave)
        fila.append(agora)
        self._esquecer_paradas(agora)
        while len(self._eventos) > self.max_chaves:
            self._eventos.popitem(last=False)
        self._agendar_faxina(agora)

    def _agendar_faxina(self, agora: float) -> None:
        """Marca a próxima faxina para quando vence a chave parada há mais tempo. Sem chave, não há temporizador.

        Quem chama já tirou as chaves vencidas com o mesmo ``agora``, então ``falta`` é sempre positivo. Se o temporizador
        disparar um instante antes, a faxina não acha nada vencido e marca de novo para o que resta."""
        if self._faxina is not None or not self._eventos:
            return
        ultima_da_mais_antiga = next(iter(self._eventos.values()))[-1]
        falta = max(0.0, self.janela - (agora - ultima_da_mais_antiga))
        self._faxina = threading.Timer(falta, self._faxinar)
        self._faxina.daemon = True
        self._faxina.start()

    def _faxinar(self) -> None:
        with self._trava:
            self._faxina = None
            agora = self._relogio()
            self._esquecer_paradas(agora)
            self._agendar_faxina(agora)

    def _esquecer_paradas(self, agora: float) -> None:
        """Tira da memória as chaves sem pedido dentro da janela. A ordem é a do último uso, então as paradas estão no
        começo: a conta para na primeira chave ativa. Assim um IP não fica guardado depois da janela."""
        while self._eventos:
            primeira = next(iter(self._eventos.values()))
            if primeira and agora - primeira[-1] < self.janela:
                break
            self._eventos.popitem(last=False)

    def __len__(self) -> int:
        return len(self._eventos)


_TRAVA_CONJUNTA = threading.Lock()


def permitir_todos(verificacoes: Sequence[Tuple[LimiteDeTaxa, str]]) -> Optional[Tuple[int, LimiteDeTaxa, int]]:
    """Conta o pedido em todos os limites, ou em nenhum se algum estiver cheio.

    Devolve ``None`` quando o pedido passa; senão ``(posição na lista, limite que barrou, segundos de espera)``.
    """
    with _TRAVA_CONJUNTA:
        for posicao, (limite, chave) in enumerate(verificacoes):
            espera = limite.espera(chave)
            if espera:
                return posicao, limite, espera
        for limite, chave in verificacoes:
            limite.contar(chave)
    return None


class Execucao:
    """Até ``vagas`` execuções ao mesmo tempo, em threads próprias, e até ``fila`` esperando a vez.

    - Cheio (vagas e fila tomadas): recusa na hora, com ``OCUPADO``.
    - Passou do ``tempo_maximo`` (espera mais execução): ``TEMPO_ESGOTADO``. Se ainda estava na fila, sai dela sem rodar; se
      já rodava, termina sozinho e só então devolve a vaga. Assim o número de execuções nunca passa do teto, nem quando
      quem pediu já desistiu.
    """

    OK, OCUPADO, TEMPO_ESGOTADO = "ok", "ocupado", "tempo_esgotado"

    def __init__(self, vagas: int, fila: int, tempo_maximo: float, nome: str = "conector"):
        if vagas < 1 or fila < 0 or tempo_maximo <= 0:
            raise ValueError("vagas e tempo_maximo precisam ser positivos, e a fila não pode ser negativa.")
        self.vagas, self.fila, self.tempo_maximo = vagas, fila, tempo_maximo
        self._executor = ThreadPoolExecutor(max_workers=vagas, thread_name_prefix=nome)
        self._ocupadas = 0
        self._trava = threading.Lock()

    @property
    def ocupadas(self) -> int:
        """Execuções rodando mais as que esperam na fila."""
        with self._trava:
            return self._ocupadas

    def executar(self, funcao: Callable[[], Any]) -> Tuple[str, Any]:
        """``(OK, o que a função devolveu)``, ``(OCUPADO, None)`` ou ``(TEMPO_ESGOTADO, None)``. Erro da função sobe."""
        with self._trava:
            if self._ocupadas >= self.vagas + self.fila:
                return self.OCUPADO, None
            self._ocupadas += 1
        try:
            futuro = self._executor.submit(funcao)
        except RuntimeError:  # executor encerrado
            self._liberar(None)
            return self.OCUPADO, None
        futuro.add_done_callback(self._liberar)
        try:
            return self.OK, futuro.result(timeout=self.tempo_maximo)
        except TempoEsgotado:
            futuro.cancel()  # na fila, sai sem rodar; rodando, segue até o fim e a vaga volta no callback
            return self.TEMPO_ESGOTADO, None

    def _liberar(self, _futuro: Any) -> None:
        with self._trava:
            self._ocupadas -= 1

    def encerrar(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
