"""Locally provisioned staff identities for the returns desk."""
import re
import sqlite3

import click
from flask import g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


def init(db):
    db.execute("CREATE TABLE IF NOT EXISTS staff_accounts(email TEXT PRIMARY KEY, password_hash TEXT NOT NULL)")
    db.commit()


def create_account(db, email, password):
    email = email.strip().casefold()
    if not re.fullmatch(r"[a-z0-9._+\-]+@bathroomspareparts\.co\.uk", email):
        raise ValueError("Enter a Bathroom Spare Parts company email.")
    if len(password) < 12:
        raise ValueError("Use at least 12 characters for the password.")
    try:
        with db:
            db.execute("INSERT INTO staff_accounts VALUES (?,?)", (email, generate_password_hash(password)))
    except sqlite3.IntegrityError:
        raise ValueError("This account already exists.") from None


def register(app, db):
    @app.cli.command("create-staff")
    @click.argument("email")
    @click.password_option()
    def provision(email, password):
        """Create a local staff login for EMAIL."""
        try:
            create_account(db(), email, password)
        except ValueError as error:
            raise click.ClickException(str(error)) from None
        click.echo("Staff account created.")

    @app.route("/staff/login", methods=["GET","POST"])
    def login():
        error = ""
        if request.method == "POST":
            email = request.form.get("email","").strip().casefold()
            account = db().execute("SELECT * FROM staff_accounts WHERE email=?", (email,)).fetchone()
            if account and check_password_hash(account["password_hash"], request.form.get("password","")):
                session.clear()
                session.permanent = True
                session["staff_email"] = account["email"]
                return redirect(url_for("queue"), 303)
            error = "The email or password was incorrect."
        elif g.staff_email:
            return redirect(url_for("queue"))
        return render_template("login.html", public=True, error=error), 401 if error else 200

    @app.post("/staff/logout")
    def logout():
        session.clear()
        return redirect("/", 303)
