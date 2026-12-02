
| **Paradigma Matemático**               | **Estrutura Geométrica Explorada**           | **Limitação dos Codecs Atuais Superada**     | **Principal Gargalo Técnico**                             |
| -------------------------------------- | -------------------------------------------- | -------------------------------------------- | --------------------------------------------------------- |
| **EDPs Elípticas / Laplace**           | Interpolação harmónica global em $360^\circ$ | Causalidade unidirecional (Norte/Oeste)      | Resolução de sistemas esparsos na decodificação           |
| **Transporte Ótimo ($W_1$)**           | Deslocamento lateral de massa entre linhas   | Explosão de erro em bordas inclinadas        | Complexidade $O(N^3 \log N)$ e reversibilidade inteira    |
| **Teoria de Morse / _Tree of Shapes_** | Inclusão topológica de curvas de nível       | Redundância isotrópica em regiões fechadas   | Custo em bits da serialização de contornos                |
| **_Lifting_ Tropical (Max-Plus)**      | Morfologia não-linear multiescala            | Fenómeno de Gibbs (_ringing_) das _wavelets_ | Falta de teoria espectral para otimização de filtros      |
| **Autómatos Celulares Inversos**       | Regras geradoras determinísticas             | Limite estatístico de Shannon em padrões     | Codificação NP-difícil (assimetria extrema)               |
| **MST / Percursos Adaptativos**        | Caminhos ao longo de isointensidades         | Varredura _raster_ ou Hilbert estática       | _Overhead_ estrutural de $\approx 2$ bits/pixel da árvore |
