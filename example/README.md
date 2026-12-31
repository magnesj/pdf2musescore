# Example

*If Ye Love Me* by Thomas Tallis, adapted by S. O. S. (2004) and typeset by Stan Sanderson.

Source: the [Mutopia Project](https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=412)
(Mutopia-2014/08/05-412), original file
[tallis-love-a4.pdf](https://www.mutopiaproject.org/ftp/TallisT/tallis-love/tallis-love-a4.pdf).
The typesetter placed it in the public domain.

| File | What it is |
|---|---|
| `tallis-if-ye-love-me.pdf` | The source PDF, **with the piano reduction on page 2 removed**: the tool would read it as more music |
| `tallis-if-ye-love-me.mscz` | What `pdf2mscz convert` made of that PDF, then corrected: "He may" is two words (the PDF hyphenates it in three voices), and the tempo of 70 from the source is added |

```powershell
.venv\Scripts\pdf2mscz convert example\tallis-if-ye-love-me.pdf
```
