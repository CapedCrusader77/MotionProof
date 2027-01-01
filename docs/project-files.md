# A project as one file

`motionproof/persistence/archive.py`. *Save as a file* in the menu of a project packs its models with their
CAD files and history, its experiments with every result, the analyses, scans and measurements into one zip
file. *Open a project file* makes a project of it, in the same or in another workspace: to keep a study, to
move it from a laptop to a server, or to hand it to somebody who is to check it.

```bash
motionproof project export PRJ_001 elbow.zip
motionproof project import elbow.zip --home other-workspace
```

REST: `GET /projects/{id}/archive`, `POST /projects/import` with the file as `file`.

## What comes out at the other end

Everything gets a new id, so a file can be opened twice or beside other projects; references between the
parts are changed to match. The numbers are copied as they are. An experiment of the new project replays to
the last bit where the same version of MuJoCo is installed, runs from its own copy of the model, and can be
continued or made longer. What was running when the file was made is marked as interrupted and can be resumed.

Left out are the pictures of the report and changed solids that MotionProof makes again when they are asked
for. Of a model that the command line registered somewhere on your disk only the files that belong to it are
packed, with the meshes and includes its dynamics model names, not what lies beside them.

## Files from somebody else

A project file is checked before anything in it is used: every entry must lie inside the project, links are
refused, the size is limited before it is unpacked (1 GB packed, 4 GB unpacked; a larger project is refused when it is saved), and a dynamics model or a
parts list that refers to a file outside the project is refused, as are XML files that declare entities. When
anything is wrong nothing is left behind. `tests/integration/test_project_archive.py` tries 18 such files, and
compares a project before and after the way.

A project file holds everything of the project, CAD files included. Send it only to those who may see them.
