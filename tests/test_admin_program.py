import json
from dataclasses import replace

import pytest

import admin_ops
import admin_program


def make(args, **permissions):
    task = {'instruction': 'ADMIN_EXEC '+json.dumps(args), 'role': "worker", 'task_id': "a"}
    flow = {'plan': {"plan_id":"example","tasks":[task]}, 'state': "EXECUTING", 'revision': 1,
                'approved': ["example",1], 'allow_admin': True, 'allow_write': True}
    flow.update(permissions)
    return admin_program.Program.from_plan(admin_ops.command(task, flow),flow,task)


def test_exact_arguments_no_expansion_no_input(system_program_fixture):
    args = ["/usr/bin/printf", "%s", "a b", "$HOME", "*", "--help", ""]
    p = make(args)
    run = p.invocation()
    assert run[run.index("--")+1:] == args
    assert "--expand-environment=no" in run
    assert "--property=PrivateNetwork=yes" in run
    assert "--property=StandardInput=null" in run
    assert "--property=PrivateNetwork=yes" not in make(args,allow_network=True).invocation()
    assert p.digest() != replace(p,network=True).digest()
    assert p.digest() != replace(p,worker="other").digest()
    with pytest.raises(RuntimeError):
        replace(p,identity=()).invocation()


def test_program_fail_closed(tmp_path):
    f=tmp_path/"tool"
    f.write_text("example")
    f.chmod(0o755)
    for args in (["echo"], [str(f)], ["/usr/bin/echo","\u202etest"],["/usr/bin/echo","\n"],
                 ["/usr/bin/echo",None], ["/tmp/../usr/bin/echo"], [],["/usr/bin/missing-example"]):
        with pytest.raises(RuntimeError):
            make(args)
    for permission in ({'allow_admin': False},{'allow_write': False},{'approved': None},
                       {'state': "WAITING_APPROVAL"},{'revision': 2}):
        with pytest.raises(RuntimeError):
            make(["/usr/bin/true"],**permission)
    with pytest.raises(RuntimeError):
        admin_ops.command({'instruction': "run",'role': "A"+admin_ops.ADMIN_ONLY},{})
