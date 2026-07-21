def status_payload(container):
    return {"database":str(container.settings.database),"scan_counts":container.scans.counts(),"products":container.settings.section("products")}
